# 角色矩阵与机密数据可见性

## 三类岗位

财务（`Accounts Manager/User`）、采购（`Purchase Manager/User`）、仓库（`Stock Manager/User`）。菜单可见性不是安全边界，服务端过滤才是。

## 硬规则

1. **机密条目必须是显式配置，禁止关键词猜测**：由 `Ashan Confidential Expense` 规则表（company / match_type / match_value / level / is_active）定义，派生只读字段 `is_confidential` 由服务端计算，前端不得传值。
2. **机密条目仅财务可见**：`Accounts Manager/User` 与 `System Manager` 可见；采购、仓库一律在服务端剔除，不下发到前端。
3. **导出与打印同门禁**：页面看不到的，导出 Excel / PDF / 打印模板也不许出现。禁止"前端隐藏、后端照发"。
4. **Workspace 必须角色化**：7 个 Workspace 不得 `public=1 + roles=[]`；导航可见性必须与页面 `roles` 一致，禁止"导航可见、点进去 403"。
5. **账单/整算/电汇/月结不对采购与仓库开放**；库存台账对仓库只给数量，金额列脱敏为 `-`。
6. 已知机密条目（初始配置）：`会计工资`（吉众，无票支出，自动生成 15 日）、`耐迪保密招待费`（祺富，孟祥山大账，自动生成 20 日）。送礼/招待类待用户给精确清单后补录。
7. 机密条目查看需留审计痕迹（谁、何时、哪张单、哪个条目）。

## 验收

三岗位账号各跑一次：导航分组、页面 403、账单行可见性、导出文件行数、库存台账金额列；输出「角色 × 页面 × 是否可见」三元组留证。

细则见 `docs/ai/ROLE_MATRIX_AND_CONFIDENTIAL_DATA.md`。
