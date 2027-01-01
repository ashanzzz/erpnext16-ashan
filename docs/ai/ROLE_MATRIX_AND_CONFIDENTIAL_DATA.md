# 角色矩阵与机密数据可见性规范

A02 月结补录已确认 B 方案，详见[规则 17](../../.agents/rules/17_role_matrix_and_confidential_data.md)。其余提议仍需独立确认。适用于采购、仓库、财务三类岗位与全部账单/台账/整算/月结页面。

## 一、历史调查记录（当前状态须重新核验）

1. **7 个 Workspace 全部 `public = 1`、`roles = []`**：任何登录用户都能在左侧导航看到【Accounting and Finance】【Vehicle Fuel Hub】等全部分组。页面本身有 roles 限制，点进去会 403，但"有哪些模块"对所有人可见。
2. **账单与整算类页面把财务数据开给了采购/仓库**：

   | 页面 | 当前 roles（节选） | 问题 |
   | :--- | :--- | :--- |
   | `qifu-billing-workbench` | Accounts / **Purchase Manager/User** / System Manager | 采购可看祺富大账簿 |
   | `jizhong-billing-workbench` | Accounts / **Purchase Manager/User** | 采购可看吉众账单 |
   | `reimbursement-picker`（整算申请） | Accounts / **Purchase Manager/User** | 采购可看全部整算明细 |
   | `wire-transfer-picker`（自办电汇） | Accounts / **Purchase** / **Stock** | 仓库可看电汇凭证 |
   | `monthly-settlement-picker` | Accounts / **Purchase** / **Stock** | 三类岗位共用入口，须分别校验字段与操作 |
   | `stock-ledger-workbench` | Stock / **Accounts** | 仓库=数量，财务=数量+金额，当前两者都看金额 |
   | `procurement-flow-overview` | **All** | 全员可见 |

3. **没有任何"机密条目"概念**：`services/` 下不存在 `confidential / sensitive` 过滤逻辑，只有 DocType 级权限。
4. **机密条目确实存在且是自动生成的**（`services/billing_recurring_service.py` → `DEFAULT_RECURRING_CONFIGS`）：

   | 公司 | 费用名称 | 类别 | 默认金额 | 自动生成 | 备注（原文） |
   | :--- | :--- | :--- | ---: | :--- | :--- |
   | 天津吉众科技有限公司 | 会计工资 | 无票支出 | **2,400.00** | 是（15 日） | 吉众每月固定无发票会计工资 |
   | 天津祺富机械加工有限公司 | 耐迪保密招待费 | 孟祥山大账 | **3,200.00** | 是（20 日） | 固定保密招待费支出，仅大账簿核算 |

   > 口径待确认：用户口述"会计工资 24000"，代码配置是 **2,400**（十倍差）。是笔误、还是有 10 人/10 个月的口径，必须先定，再决定是否改配置。

## 二、目标角色矩阵（仅月结补录已确认）

三类岗位与权限边界：

| 能力 | 财务（Accounts Manager/User） | 采购（Purchase Manager/User） | 仓库（Stock Manager/User） |
| :--- | :---: | :---: | :---: |
| 采购申请 / 采购执行 / 采购合同 | 可看 | 可看可写 | 只读（收货相关） |
| 收货入库 / 出库 | 可看 | 只读 | 可看可写 |
| 库存收发流水台账（数量） | 可看 | 只读 | 可看 |
| 库存台账的**金额/单价/成本** | 可看 | 不可看 | 不可看 |
| 祺富/吉众账单（大账簿） | 可看 | **不可见** | **不可见** |
| 整算申请（RR）/ 自办电汇 | 可看 | **不可见**（仅本人经手的待办可看） | **不可见** |
| 月结补录 A02 | 核票及结算，按单据权限执行 | 补录订单和入库 | 只读收货明细 |
| 会计工资 / 耐迪保密招待费 / 送礼类 | 可看 | **不可见（行级屏蔽）** | **不可见（行级屏蔽）** |
| 薪酬 / 物业 / 油卡 / 税局发票 | 财务与对应模块角色 | 不可见 | 不可见 |

## 三、实现方案（三层门 + 一层审计）

### 3.1 数据层：把"机密"变成显式字段，绝不靠关键词猜

- 新增 DocType `Ashan Confidential Expense`（子表/单表均可）：`company`、`match_type`（费用名称精确 / 供应商 / 账单类别）、`match_value`、`level`（财务专属 / 管理层专属）、`is_active`、`remarks`。
- 在账单聚合与发票/报销明细上引入只读派生字段 `is_confidential`（0/1），由规则表在写入与读取时计算，**不允许前端传值**。
- `DEFAULT_RECURRING_CONFIGS` 中 `会计工资`、`耐迪保密招待费` 增加 `is_confidential: 1`；自动生成逻辑保持不变（用户已确认"财务每月自动增加"这一行为本身要保留）。

### 3.2 服务层：统一过滤函数，所有读取接口必须过

```python
# services/confidential_service.py
def filter_confidential(rows, company, user=None) -> list:
    """按当前用户角色剔除/脱敏机密行；非财务角色返回剔除后的列表，绝不返回标记字段本身。"""
```

- 接入点（一个都不能漏）：账单工作台数据接口、整算申请列表/明细、自办电汇列表/明细、月结补录、库存台账金额列、导出接口（Excel/PDF）、打印模板。
- 判定：`Accounts Manager/User` 与 `System Manager` 可见；其余角色一律剔除。
- 导出与打印属于同一道门：**不能出现"页面看不到、导出能看到"**。

### 3.3 页面层：roles 收紧

- `qifu-billing-workbench` / `jizhong-billing-workbench` / `reimbursement-picker` / `wire-transfer-picker` 的 `roles` 移除 `Purchase *` 与 `Stock *`。
- `procurement-flow-overview` 的 `roles: ["All"]` 改为具体角色集合。
- `stock-ledger-workbench` 保留 Stock 角色，但金额模式对非财务角色禁用（按 3.2 脱敏：金额列显示 `-`，模式切换按钮隐藏）。

### 3.4 导航层：Workspace 角色化

- 7 个 Workspace 的 `public` 改为 0，`roles` 配置为对应岗位角色；侧边栏（`ashan_cn_sidebar_v2.js`）按 `frappe.boot` 中的 workspace 权限过滤，**不显示点进去会 403 的分组**。

### 3.5 审计层（P2）

- 财务角色查看机密行时写 `Ashan Confidential Access Log`（谁、何时、哪张单、哪个条目），供事后追溯。

## 四、待用户确认的三件事

1. **会计工资金额**：配置是 2,400/月，用户口述 24,000。以哪个为准？
2. **仓库是否可看库存金额**：当前台账对 Stock 角色开放金额模式。按本规范将屏蔽，请确认。
3. **购物/送礼类机密清单**：除"会计工资""耐迪保密招待费"外，还有哪些费用名称或供应商必须列入机密（如"送礼""招待"类）？需要精确清单，避免误伤正常报销。

## 五、验收标准

1. 采购账号不得因获得月结补录权而进入账单、整算或电汇。核对采购录入、财务核票及结算、仓库只读收货，再检查未获授权的公司、原生单据、关联详情、导出和打印。
2. 用仓库账号登录：库存台账可看数量，金额列全部为 `-`，金额模式不可切换。
3. 财务账号按原有授权范围核票、处理整算，缺少提交权限时只允许已有的非提交操作。
4. 三个角色分别导出一次账单 Excel：非财务导出的文件里不出现机密条目（文件行数与页面行数一致）。
5. 全部改动前后各跑一次「机密条目可见性探针」，输出三元组（角色、页面、是否可见）留证。
