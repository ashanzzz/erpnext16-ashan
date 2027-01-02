# Ashan ERPNext 16 项目状态与设计交付台账 (Project Status Ledger)

## 原生化重构台账 R0–R10 · 2027-01-02

当前 **R0 已完成首轮隔离站检查，R1 的空样式优化已实测，整体仍在进行**。基线 `7ad8cd93ae0c`。详见 [独立复核及测试记录](docs/ai/NATIVE_R0_AUDIT.md) 和 [清单生成方法](docs/ai/ASHAN_UI_SYSTEM_WORKBENCH.md)。本台账记录工作进度，审批仍按 [原流程](docs/architecture/ARCHITECTURE_APPROVAL_WORKFLOW.md) 办理。旧 P0–P5 是历史设计里程碑，和下方页面编号分开使用。

| 批次 | 状态 | 前置、负责人及下一项验收 |
|---|---|---|
| R0-A | AUDITED | 工程维护者已核对源码、官方版本和站点元数据。离线测试修复 `b2e11ac`，目录及清单 `9270e6a`。运行证据仅本机保存 |
| R0-B | TESTING | 隔离站已建并按需停机。合成账套、9 个角色身份、29 页首屏已检查。[#174](https://github.com/ashanzzz/erpnext16-ashan/pull/174) 修复测试隔离。空站字段及旧薪酬依赖待解决 |
| R1 | TESTING | #171 已批准并合入 `f9478e0`。[#173](https://github.com/ashanzzz/erpnext16-ashan/pull/173) 通过 12 组前后对比，待合并。新站字段审批 [#176](https://github.com/ashanzzz/erpnext16-ashan/pull/176)、[#177](https://github.com/ashanzzz/erpnext16-ashan/pull/177) 各自独立，禁止自行批准 |
| R2 | TESTING | 依赖 R0-B。以原生 Form、List、Report 对照 Kit 和 Shell 的 18 个重名变量，验证焦点、暗色、字号、布局和资源 |
| R3 | TESTING | 依赖 R0-B。先对 W01 的五个工作区做角色对照。分别验证旧布局、Apps、上下文、P27，禁止推定权限政策 |
| R4 | UNVERIFIED | R2、R3 后先做 P21，再做 P08、原生采购、P09。保留旧入口，三视口双模式及差额再现 |
| R5 | TESTING | R4 后 P01–P08，逐开关核对原生单据链、部分收货、退货和计价 |
| R6 | TESTING | R4 后 P09–P15、P21–P22，凭证、支付、对账、月结、反审核与导出一致 |
| R7 | UNVERIFIED | R4 后 P16–P20、P23–P26，先锁合成样本，对比两套算薪、物业及合规 |
| R8 | TESTING | P28 首批、P17 历史输出及 P04、P20、P23、P24 独立打印已有分支验证。按 `print_sites` 核查其他打印出口、权限与纸张，再复核 P27、P29 和未入菜单的页面 |
| R9 | UNVERIFIED | 各批持续采样。仅在依赖、功能等价、资源差值和回退有证据后清理 |
| R10 | BLOCKED | 逐项复测、确认无未解释差异、交付前后图及发布回退演练。生产另批 |

### 第十轮 · 本人申请、授权范围与剩余工作 · 2027-01-02

| 范围和分支 | 本轮验收 | 下一项 |
|---|---|---|
| P01、P02、P03 [#201](https://github.com/ashanzzz/erpnext16-ashan/pull/201) `2821282` 基于 #183 | 服务端按当前账号的制单归属过滤，保留单据权限。核对部分下单、部分收货、覆盖量和混合单位 | 多供应商、退货、停止、跨单位换算、大量历史及新装字段 |
| P01、P02、P03 [#202](https://github.com/ashanzzz/erpnext16-ashan/pull/202) `a6fe519` 基于 #200，依赖 #201 | 本人申请优先，采购待办默认授权范围。尚未收齐包含待下单部分，不应相加。进度与关联抽屉已测 | 采购及收货批量录入、跨公司返回、窄屏明细和大数值 |
| P11 [#203](https://github.com/ashanzzz/erpnext16-ashan/pull/203) `4838667` 基于 #188 | 默认本人制单，报销人独立检索。按父单去重计算待付。隔离站用现金科目核对两次付款、逆序撤销、发票余额和总账平衡 | 银行科目、跨公司同号的共享额度引擎、代办归属政策、长单号和移动端自定义列布局 |

三项均为草稿，未合并或部署。第十轮证据和未决事项见[审计记录](docs/ai/NATIVE_R0_AUDIT.md)。

### 第九轮 · 先看申请和采购进度 · 2027-01-02

| 页面及依赖 | 本轮可复核结果 | 尚需验证 |
|---|---|---|
| P05 [#198](https://github.com/ashanzzz/erpnext16-ashan/pull/198) `1d8a136` | 切换公司时立即清除旧明细，失效请求不回写，失败可重试。修复原生付款单缺少可选业务模式时的查询报错 | 有权限和无权限岗位的付款样本，字段存在站点的实际显示 |
| P05 [#199](https://github.com/ashanzzz/erpnext16-ashan/pull/199) `4c18916` 依赖 #198 | 首屏列表、行内展开、本页查找、九环节切换、统计折叠、手机选单。五档宽度及返回物料申请已测 | 每环节最多返回 100 条，未覆盖完整历史。混合单位、退货、停止和实际票款进度待对照 |
| P01 [#200](https://github.com/ashanzzz/erpnext16-ashan/pull/200) `cceee85` 依赖 #180 和 #179 服务 | 取消常驻教程，清除筛选保留范围及视图。单号视图修复右侧制单人截断。已测键盘及空态恢复 | 明细宽表、实际岗位、触摸控件和公司切换时的全部请求仍需核验 |

均为草稿。核对 #195–#200 头提交及每项两条远程检查，均成功。未合并、未发布。下一批沿 P02 采购执行、P03 收货和 P10 月结补录检查已处理记录、关联单、返回后的筛选及选择。打印继续按 PRN 清单验证。见[隔离测试证据及限制](docs/ai/NATIVE_R0_AUDIT.md)。

### 第八轮 · 日常操作与页面重构 · 2027-01-01

每个页面先记录用户打开时要判断什么、下一步常用操作、需要保留的上下文，再检查失败、返回和只读状态。只在出现问题或不可逆操作前说明后果。正常状态不常驻教程、成功框或重复标题。原生左侧导航继续由 Desk 管理。

| 页面 | 已在隔离站验证的操作 | 下一项验收 |
|---|---|---|
| P28 [#195](https://github.com/ashanzzz/erpnext16-ashan/pull/195) 基于 #187 | 选格、编辑栏、F2、撤销重做、光标插入字段、纸张与屏幕缩放分离、预览与返回。1366 下整页宽 730，页宽模式 988 | 原生输入法候选、长表、深色、高倍率、多用户版本与低配机器。保留薪资公司提示 |
| P24 [#196](https://github.com/ashanzzz/erpnext16-ashan/pull/196) 基于 #191 | 先核对应付、已开票与待开票，再筛选场地，展开查看押金、税额、租期、关联发票。单公司免重复合计 | **年度归属待核**。现有年度服务按启用合同取数，未按日期裁切。未擅自修改结算口径 |
| P20 [#197](https://github.com/ashanzzz/erpnext16-ashan/pull/197) 基于 #193 | 账期、日输入、公司金额与合计。Enter 向下，Shift+Enter 向上。草稿读入不提示刚刚保存，清空收进更多 | 导入实际历史文件、完整键盘路线、多用户并发、手机连续录入与已有跨公司访问政策 |

三项仍为独立草稿，先审对应前置分支，再换基线重跑检查。交互试用文件仅在本机，未上传。P05 采购流程总览、P23 水电、P27 权限中心等继续按实际任务路径复核。详情见[第八轮操作验收](docs/ai/NATIVE_R0_AUDIT.md)。

### 自定义打印全量重构 · 第七轮 · 2027-01-01

**状态为分批测试，未合并和部署。** 打印覆盖工作室、原生打印、各业务页、版本、权限、Excel、PDF、附件、计次与实体输出。静态清单新增 `print_sites`，当前审计分支的 16 个源文件共 49 处调用或配置候选，按位置跟踪，不折算成已完成百分比。

| 编号与范围 | 本轮结果 | 下一项核验 |
|---|---|---|
| PRN01 [#187](https://github.com/ashanzzz/erpnext16-ashan/pull/187) 工作室 | 先查模板，按需进入设计，选择单据时再取近期记录。五档宽度实测 | 确认首屏顺序、长列表、键盘与深色主题。先评审 #185、#186 |
| PRN02 [#185](https://github.com/ashanzzz/erpnext16-ashan/pull/185) 引擎、[#190](https://github.com/ashanzzz/erpnext16-ashan/pull/190) 备用打印 | 修正大写分位、有效零、整单和分页来源。补入无业务数据的出厂版式。23 行 Chromium PDF 为 11、11、1 | 复核折扣、负数、真实税差、超长行、打印驱动与纸张边界。不自动分摊差额 |
| PRN03 [#186](https://github.com/ashanzzz/erpnext16-ashan/pull/186) 授权与版本 | 六个临时账号、两家公司，临时模板完成 Excel 导入、版本、JSON 备份恢复和删除后回滚 | 复核原生 DocType 直达、模板公司变更、岗位打印授权和四张测试站未绑定薪资模板。未自动补权或绑定 |
| PRN04 [#188](https://github.com/ashanzzz/erpnext16-ashan/pull/188) 整算与发票 | 合并前校验页数，使用实际纸张与边距，保留发票原件页面。依赖 #185 | 核对同页数不同版本、重试与审计、实际纸张、附件失败和并发计次 |
| PRN05 [#189](https://github.com/ashanzzz/erpnext16-ashan/pull/189) 旧薪酬 | 两主体同月历史快照、打印数据与 Excel 隔离通过。缺旧字段时保护未核算账期 | 对照实际历史样本、两家签收单与信封、打印授权、薪资导出辅助列。禁止猜测旧新字段关系 |
| PRN06a [#191](https://github.com/ashanzzz/erpnext16-ashan/pull/191) 物业、租赁 | 复现并修复切换公司后正文仍是前一公司的问题。租赁按合同分项税额显示，月结读原单，水电按类型归集并核对合计 | 旧账实样、低分辨率、长合同分页、原生打印权与分公司授权仍待验收 |
| PRN06b [#192](https://github.com/ashanzzz/erpnext16-ashan/pull/192) 物业 Excel | 已存月结不套入现行合同。三入口各三种范围，重开 9 份文件共 20 张工作表。差一分钱、无效范围拒绝 | 旧快照税率与总额不一致时人工核对。未调 Excel 桌面引擎或实体打印机 |
| PRN06c [#193](https://github.com/ashanzzz/erpnext16-ashan/pull/193) 工作餐 | 完整日历及金额核对、保存时序、跨月与核定保护。28、29、31 天样张各一页 | 既有两主体访问政策待单独核对，真实 Excel 导入、并发、长备注及 30 天版本未验收 |
| PRN06d [#194](https://github.com/ashanzzz/erpnext16-ashan/pull/194) 采购发票 | 清单绑定已加载筛选和单据公司，66 行横向 A4 四页，打印前核对总计。人民币版式遇到外币或缺少币种时暂停 | 真单、税差与历史零值、外币显示和汇总规则、跨公司岗位及打印权未验收。未做汇兑 |
| PRN06e 其他独立出口 | 原生采购与电汇、两家公司各自的薪资工作台仍有独立入口 | 按原模板分别验证汇总、签收、信封、辅助列、权限和分页。不得复用两家薪资表单 |
| PRN07 报表和原生入口 | 15 个报表及原生 Form、List 和 Print Format 保持独立验收 | 用户角色、批量选单、实际站点 Print Format、导出与附件权限逐项核实 |

关联修复见 #180 `fbea8a8`、#183 `10f3dba`。先 #179，再 #183，再 #180，避免新界面在旧服务上缺少动作标志。完整证据见[第六轮审计](docs/ai/NATIVE_R0_AUDIT.md)。

### 月结岗位 A02 · 第五轮 · 2027-01-01

**业务已确认 B，代码待审，生产未变。** 采购补录，财务负责后续发票和结算，仓库只读收货。仅凭岗位名称不能补授原生权限。审批和测试证据分别记录。

| 任务 | 已验证 | 下一项 |
|---|---|---|
| [#183](https://github.com/ashanzzz/erpnext16-ashan/pull/183) 权限与工作台 | 依赖 #179。两家公司、九种岗位组合、授权与拒绝、三岗界面、部分关联单据。授权财务经合成订单、入库、开票与整算核对金额后回滚 | 存量组影响清单、混合来源、原生详情状态、导出打印、重复补录及无票流程。未付款 |
| [#182](https://github.com/ashanzzz/erpnext16-ashan/pull/182) 整算候选 | 缺失的 `cint` 导入已复现和修复，正常行及赠品行回归通过 | 独立审查，和 #183 配套验收。保留原税率及分摊规则 |
| [#184](https://github.com/ashanzzz/erpnext16-ashan/pull/184) 岗位规则 | 单独记录规则 17 及角色矩阵的月结例外 | 不改变 B01、W01 及其他审批。禁止自动同步授权组 |

本次相对 #179 的差异门禁通过。#179 与 #183 一次性对 main 比较触发共享文件上限，必须按依赖分批审查。#179 合入后才能把 #183 改为面向主线，重新执行门禁及回归。详见[第五轮记录](docs/ai/NATIVE_R0_AUDIT.md)。

### 现场使用顺序 · 第四轮

| 任务 | 已确认的使用方式 | 进度与待验收 |
|---|---|---|
| P01 物料申请 | 首先查看本人或授权范围内已提交的申请，核对有没有下单、收货到哪一步，查看关联单据，随时可以新建 | [#180](https://github.com/ashanzzz/erpnext16-ashan/pull/180) `22ed3fd` 依赖 [#179](https://github.com/ashanzzz/erpnext16-ashan/pull/179) `3700cf2`。原生五阶段已在隔离站复测，已停止仅测呈现与筛选。待逐岗位和大数据测试 |
| P10 月结补录 | 月结供应商，已自行采购且当时没有来得及申请，按实际入库信息补录 | [#179](https://github.com/ashanzzz/erpnext16-ashan/pull/179) 已明确补录入口及生成订单、入库单的后果。A02 已确认，见第五轮。未完成发布验收 |
| 设计 | 延续已认可的视觉方向，统一侧栏、列表与详情 | 仍有 27 页尚未取得现场工作顺序。保持逐页评审，不能把视觉意见用作权限、架构合并或生产批准 |

### 采购界面与业务侧栏 · 第三轮

| 任务 | 实测与审查 | 下一项 |
|---|---|---|
| R3 导航 | [#178](https://github.com/ashanzzz/erpnext16-ashan/pull/178) `10fb3a9`，保留原生分组与公司来源，复核当前页与键盘往返 | 检查空公司、更多角色、暗色、原生非业务侧栏和不同启动布局 |
| R2、P01、P10 | [#179](https://github.com/ashanzzz/erpnext16-ashan/pull/179) `e1d34f4`，按物料查整单，区分入库与未开票金额。当时 A02 待确认，已在第五轮取得决定 | 复核商业数据可见范围、查询上限、上下游单据、金额精度和空站税价依赖 |
| P01 物料申请 | [#180](https://github.com/ashanzzz/erpnext16-ashan/pull/180) `0e31a55`，依赖 #179 返回单位和共用样式，整单动作随选择及已有权限显示 | 覆盖更多岗位、重复提交、修订撤销、混合单位和批选所影响单据 |
| R0 新站 | [#181](https://github.com/ashanzzz/erpnext16-ashan/pull/181) 仅申请复用既有物料申请开票覆盖字段 | 先审批，后独立实现和全新空站复验。九项临时税价字段另审 |
| 逐页设计 | P01 和 P10 有离线可交互样板，P01–P29 均有本机截图和首要任务选项 | 记录使用者表达的操作顺序、要保留和要去除的内容。未收到意见时保持待确认，禁止代填或批量套用 |

三个实现均为草稿，未合并或上线。详见[复测证据、已知差异与回退](docs/ai/NATIVE_R0_AUDIT.md)。当前隔离站已停机。

### 接力约定

工程维护者按批次取最早依赖满足的任务，下一步核对 #176、#177 的审批及基线，分批处理安装差异。同步跟进 P17 旧薪酬入口、W01 入口范围与 B01 账单口径。先执行 `git status -sb`、`git rev-parse HEAD`、`python scripts/ai_architecture_query.py sidebar`，按目录文档在新目录生成清单。以 `doctype + name`、`path + function` 区分新增或消失的对象。不要手改生成物。每次更新本表的状态、证据、下一步，附上版本、受影响对象、角色与公司、测试及跳过、PR、回退提交。角色或财务规则有分歧时单列 `POLICY_DECISION`，保留原行为，交业务负责人确认。

下表每项已按 Page JSON 确认名称和声明角色数量。**SMOKE 只代表测试管理员首屏检查，TESTING 为有部分实测，未完成整页验收**。默认负责人为对应页面与服务的维护者，依赖所在批次，风险为业务数据或权限，回退点为该项实施前的基线，未单列的项目尚无实施 PR。名称与角色数不证明可访问。保留指保留复杂工作台，扩展指以原生表单或列表为主，待比对项不删除。

| ID | 阶段 | 路由名 | 角色数 | 候选取舍与下一条验证 | 状态 |
|---|---|---|---:|---|---|
| P01 | R5 | `material-request-workbench` | 5 | 首次默认已提交，按整单进度筛选并查看关联单据。本人及授权范围、剩余数量已测，覆盖字段的空站安装待核 | TESTING #179 #180 #181 #200 #201 #202 |
| P02 | R5 | `procurement-execution-workbench` | 5 | 待采购按本人或授权范围，部分执行余量已测，跨单批选待验 | TESTING #201 #202 |
| P03 | R5 | `material-receipt-workbench` | 3 | 分批收货余量已测，退货和仓库范围待验 | TESTING #201 #202 |
| P04 | R5 | `purchase-invoice-center` | 5 | 采购发票清单已测合成分页，逐行税差与付款关联待查 | TESTING #194 |
| P05 | R5 | `procurement-flow-overview` | 1 | 保留流程总览，核对异常数量和源单权限 | SMOKE |
| P06 | R5 | `contract-workbench` | 7 | 比对合同表单、归档、履约和深链接 | SMOKE |
| P07 | R5 | `stock-issue-workbench` | 3 | 扩展 Stock Entry，复核单位、可用量与重复提交 | SMOKE |
| P08 | R4/R5 | `stock-ledger-workbench` | 5 | 保留台账，按数量及金额独立复算，核对 Bin 和隐藏金额 | BLOCKED #176 |
| P09 | R4/R6 | `monthly-closing-center` | 15 | 保留前置矩阵，核对锁定、解锁原因和审计 | SMOKE |
| P10 | R6 | `monthly-settlement-picker` | 7 | 已自行采购未事先申请的月结采购补录。A02 已确认 B，继续核对重复补录和关联单据授权 | TESTING #182 #183 #184 |
| P11 | R6 | `reimbursement-picker` | 3 | 本人和授权范围、原生付款及撤销回写已测，银行场景待验 | TESTING #203 |
| P12 | R6 | `wire-transfer-picker` | 3 | 保留选择器，核对重复付款防护和凭证 | BLOCKED #177 |
| P13 | R6 | `tax-invoice-center` | 3 | 保留批量导入，核对查重、只读加载及异常重试 | SMOKE |
| P14 | R6 | `qifu-billing-workbench` | 3 | 保留共享列布局，祺富账户、金额及期间独立对账 | TESTING #175 |
| P15 | R6 | `jizhong-billing-workbench` | 3 | 保留共享列布局，吉众账户、金额及期间独立对账 | TESTING #175 |
| P16 | R7 | `employee-salary-workbench` | 3 | 比对档案表单、旧路由和公司范围 | SMOKE |
| P17 | R7 | `payroll-settlement-workbench` | 3 | 已发放快照优先。缺少旧字段时停止测算及空白输出，正式核算仍走各公司工作台 | TESTING #189 |
| P18 | R7 | `qifu-hr-salary-workbench` | 3 | 保留祺富独立表单，核对实发、双账期与凭证 | SMOKE |
| P19 | R7 | `jizhong-hr-salary-workbench` | 3 | 保留吉众独立表单，核对工时、倒休、反推和配钞 | SMOKE |
| P20 | R7 | `meal-settlement-workbench` | 4 | 单证、连续保存、录入与状态已测，核对来源和重复归集 | TESTING #193、#197 |
| P21 | R4/R6 | `oil-card-ledger` | 3 | 保留台账，核对主副卡、充值、消费、撤销与月结 | SMOKE |
| P22 | R6 | `vehicle-toll-ledger` | 3 | 保留通行费台账，核对押金、车辆及月度凭证 | SMOKE |
| P23 | R7 | `property-settlement-workbench` | 3 | 水电单证与工作簿已测，核对读数、分摊和导出舍入 | TESTING #191、#192 |
| P24 | R7 | `lease-settlement-workbench` | 3 | 年度对账、单证与历史输出已测，年度归属待核 | TESTING #191、#192、#196 |
| P25 | R7 | `special-equipment-center` | 3 | 扩展设备档案，核对检验、证照历史与到期 | SMOKE |
| P26 | R7 | `environmental-management` | 3 | 扩展环保档案，核对检测异常和费用 | SMOKE |
| P27 | R3/R8 | `permission-center` | 1 | 保留有效权限预览，核对模拟与实际、审计及管理员保护 | TESTING |
| P28 | R8 | `print-template-studio` | 2 | PRN01–07 跟踪模板、预览、历史、附件、纸张及独立出口 | TESTING #185–190、#195 |
| P29 | R8 | `ui-studio` | 2 | 区分设计样板和官方组件示例，核对管理权限与按需加载 | SMOKE |

[第二轮测试证据与回退](docs/ai/NATIVE_R0_AUDIT.md) 包括合成账套、角色组合、安装差异及 [#175 账单工具栏](https://github.com/ashanzzz/erpnext16-ashan/pull/175)。P08、P12 在手工补齐测试元数据后首屏恢复，仍未通过空站安装。P17 重算依赖七个历史列，#189 已将锁定快照读取与重算分开。P23 在输入有效合成费率后恢复。B01 等待确认无整算单支出的展示范围。

### 跨页面工作清单

| ID | 覆盖面与定位 | 接下来要验证 | 状态 |
|---|---|---|---|
| W01 | 7 个 Workspace、9 个 Sidebar、Home、Dock、登录落地 | 我的业务、企业合规中心、物业与租赁、仓库与库存、车油能耗管理的公开设置先与角色规范核对，另两项复测已声明角色 | OPEN |
| D01 | 清单中全部 64 个 DocType | 46 个普通定义核 Form/List 适用性，16 个子表随父表，2 个单例走设置，逐项留证 | UNVERIFIED |
| T01 | 15 个 Report，按 ref_doctype 关联 | 合规 3、油卡及车辆 9、物业 1、整算 2，核对筛选、合计、打印和导出 | UNVERIFIED |
| F01 | hooks 中 7 个表单、6 个列表，custom 目录 6 个 JSON | 六个采购结算开关、Vehicle、定制字段及历史脚本，区分源文件和实际启用状态 | UNVERIFIED |
| X01 | HTML Block、业务中心网站页、Dashboard、打印、Excel、个人偏好、翻译 | 区分站点额外记录与版本化定义，核对原生页面受全局 CSS 影响范围 | UNVERIFIED |
| A01 | 48 个源文件中 358 个白名单函数 | 按方法和业务动作核对权限、公司、状态、幂等、事务及导出，不根据装饰器直接判定读写 | UNVERIFIED |
| Q01 | 全部页面和官方表面 | 账单已测六档工具栏与两页触摸，继续键盘、大金额、缩放、冷暖加载、重复进入及撤销恢复 | TESTING |

---

## 历史设计记录 · 2026-09-23

- **更新日期**：2026-09-23
- **设计标准**：Penpot (`design.penpot.app`) · 核心工程文件 `Ashan ERPNext 16`
- **代码底座**：ERPNext 16 / Frappe 16 (`ashan_cn_procurement`)
- **系统规范**：`AGENTS.md`、`AI_PROJECT_INSTRUCTIONS.md`、`ERPNext 16 + Penpot AI 总工作规则`

---

## 1. 当前里程碑与推进阶段

| 阶段 | 任务目标 | 状态 | 负责文件 / 交付物 | 验收结果 |
| :--- | :--- | :---: | :--- | :--- |
| **P0: 规则确立** | 确立 Penpot AI 终极工作规则与项目状态底册 | **已完成** | `PROJECT_STATUS.md`、`docs/architecture/` | 规则生效，项目所有者仅负责需求与审查 |
| **P1: Foundations** | 颜色(三层)、字阶、间距(4px)、圆角、几何尺寸 | **进行中：Penpot 基础色板已建立，待验收** | `ashan_ui_kit.css`、`01 · Foundations` | 12 个 Primitive Color 对照当前 CSS；语义色、字阶和几何尺寸待核对 |
| **P2: Global Shell** | 左侧导航(216px展开/64px缩小)、左下角公司选择器、顶栏 | **设计草稿完成，Penpot 未验收** | `ashan_cn_sidebar_v2.js`、`04 · Navigation` | A风格(Frappe原生精修)，公司上下文置于左下角 |
| **P3: 样板验证** | **油卡综合台账**（第一套完整业务样板） | **待启动** | `10 · 油卡`、`oil_card_ledger.*` | 四柱守恒、纯净台账、期初始末闭环 |
| **P4: 核心供应链** | 采购与供应链（物料申请、采购执行、收货、合同、月结） | **待启动** | `20 · 采购与供应链`、`procurement_workbench.*` | 扩展现有 stage，严禁平行实现 |
| **P5: 薪酬双体系** | 祺富人事薪酬 vs 吉众人事薪酬（物理绝对隔离） | **待启动** | `50 · 祺富`、`60 · 吉众` | 维持各自算薪引擎与工作台，绝不混用 |

---

## 2. 页面与组件规范状态

- **设计工程**：`Ashan ERPNext 16`（主工作区：`design.penpot.app`）
- **左侧侧栏规范**：
  - **展开态**：~216px，单手风琴展开，路由精确高亮，待办徽标（`ashan-sidebar-count-badge`）
  - **收缩态**：~64px，图标居中，活动模块带青绿指示微光，悬浮/点击出轻量 Tooltip
  - **左下角所属公司**：位于用户头像上方，两行布局（`所属公司` / `全部公司` / `编辑`），收缩态紧凑显示 `公司/全`
- **Penpot Foundations 起步（2026-09-23）**：现有 `Page 1` 改为 `01 · Foundations`，原空白 Board 改为 1366 × 768 的 `Foundations / Tokens`；建立 `Ashan/Primitives` 色彩 Token Set（12 个）并完成色板视觉检查。主操作语义色和 216 / 64 px 导航尺寸尚未定稿。
- **首个业务模块样板**：
  - 确认采用 **油卡综合台账** 作为 Design System 首批组件（表格、台账、四柱、状态、账期、弹窗）的验收样板。

---

## 3. 待办事项 (Next Actions)

1. [x] 确立 `ERPNext 16 + Penpot AI 总工作规则` 并建立 `PROJECT_STATUS.md`
2. [ ] 在 Penpot `Ashan ERPNext 16` 建立 `01 · Foundations` 与 `04 · Navigation` 标准画板
3. [ ] 将左下角“所属公司”交互和双状态导航生成 Penpot 兼容矢量资产包
4. [x] Penpot 官方 Remote MCP 端到端只读验证（2026-09-23）：Codex 用户配置已连接官方端点；读取到 Page 1，页面 ID 与正式文件匹配。旧 localhost 条目保留为禁用备用项。
5. [ ] 启动第一个业务样板：油卡综合台账的 Penpot 画板全面梳理
