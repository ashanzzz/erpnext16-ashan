# Ashan UI 系统工作台

本工具用于浏览**现有** Ashan UI Kit，并对授权的测试页面生成脱敏结构检查证据。它是开发者只读工具，不注册 Frappe Page、不加载到生产 Desk、不修改 UI Kit，也不是拖拽页面构建器。

## 构建目录

```powershell
$out = Join-Path $env:TEMP ("ashan-ui-" + [guid]::NewGuid())
python scripts/ui_system_workbench.py --inventory --output $out
```

上例每次写入独立目录。省略 `--output` 会覆盖 `artifacts/ui-system-catalog/` 下的同名生成文件，该目录未整体被 Git 忽略。不要暂存生成物。


- `index.html`：可搜索的 Token 与复用项目录，支持浅/深色 Token 预览。
- `manifest.json`：AI 可直接读取的结构化设计系统信息，包含 CSS/JS/复用目录的 SHA-256 指纹。

- `inventory.json` 仅在指定 `--inventory` 时生成。按 Git 已跟踪路径读取工作区文件，记录 Page、DocType、Report、Workspace、Sidebar 的元数据、角色声明、四类前端 hooks、扩展路径与顶层 `@frappe.whitelist(...)` 函数。`methods` 为空值表示未显式声明。变更前后用 `path` 和函数名核对新增、消失项，再更新 [项目台账](../../PROJECT_STATUS.md)。

`inventory.json` 的 `print_sites` 记录打印调用候选的位置、行号和类型。覆盖浏览器打印、原生 `printview`、两类打印预览、Excel 打印数据、Python 渲染和合成调用、工作表打印区域与重复标题。前端按文本标记搜索，后端按语法树筛选。每次修改打印入口都要核对变动位置和实际路由，不按条数推断可用性。别名、动态拼接和站点自定义脚本需要另查。清单不保存输出内容、单号或 URL。

清单不导入 App、不执行 hooks、不连接站点。它不能判断用户的有效权限、动态注册、路由是否启用或页面是否正常。Kit 成员扫描支持当前 `Object.assign` 多行写法，仍须对照实际实现。旧的 `scripts/tests/ashan_page_inventory.json` 为历史快照。

打开 `index.html` 即可浏览。改动 canonical UI Kit 后重新运行脚本刷新；该目录是派生物，不要手工编辑或提交。

## 检查授权测试页面

页面检查调用既有 `scripts/capture_ui_context.py`，使用 Playwright 只读加载页面，并按每个视口生成：

- 脱敏结构清单（元素、控件、表格、溢出候选、截断候选）；
- 导航状态、浏览器错误类别、网络失败与 HTTP 错误计数；
- 合成几何线框截图，不保存真实页面像素、文案、业务数据或敏感 URL 路径。

示例（需使用本机已有的 Playwright storage state；不得把登录态提交到仓库）：

```powershell
python scripts/ui_system_workbench.py --output $out `
  --page stock-ledger=https://测试环境/desk/stock-ledger-workbench `
  --page tax-invoice=https://测试环境/desk/tax-invoice-center `
  --storage-state C:\secure-local\erpnext-test-state.json `
  --viewports 1366x768,1440x900,1920x1080
```

如测试环境仅在受信任的内网提供 HTTP，可附加 `--allow-insecure-http`；目标地址仍须由现有采集器校验。输出包含 `page-audits/` 与 `audit-report.json`。本工具不自动修改页面，也不把某个 HTTP/console 错误武断判为 UI 回归；由人工/AI结合现有例外规范复核。

## AI 使用流程

1. 读取 `manifest.json`，先从 `documented_reuse` 选择已登记复用项；`detected_members` 是源码扫描结果，不应自动视为稳定公共 API。
2. 读取 `rules` 指向的 canonical 规范及目标页面源码。
3. 对需浏览器检查的页面，在测试环境运行上面的只读采集命令。
4. 在修复或样式修改后，运行：

```powershell
python scripts/verify_ai_architecture_governance.py
python scripts/verify_ui_style_governance.py
python -m unittest scripts.tests.test_ui_system_workbench -v
```

## 边界

- Token 和 API 信息由 canonical 源实时抽取；本目录中的 HTML/JSON 都是生成产物。
- 目录列出全局 Token，不推断每个页面实际使用哪个 Token。
- 当前页面证据是脱敏的结构/几何证据，不代替人工视觉审核或基于固定测试数据的真实截图对比。
- 不支持拖拽任意业务页面、改写业务 DOM、编辑 Token 并写回生产、执行单据动作或提交业务数据。
