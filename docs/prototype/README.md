# DataAgent 产品原型与前端交接

此目录交付桌面优先的可点击原型、13 张关键页面图和前端接入说明。原型基于现有 M1/M2 和产品设计，采用深绿侧栏、浅灰工作区、绿色操作与低饱和图表。所有数据、操作、时间和人员均为设计示例，当前不会调用后端或保存配置。

直接用浏览器打开 [交互原型](index.html)，无需安装前端依赖。也可从仓库根目录运行 `python3 -m http.server 5173 --bind 127.0.0.1 --directory docs/prototype`，然后访问 http://127.0.0.1:5173 。[原型图总览](gallery.html)提供全部截图，详细实施约定见[前端交接说明](frontend-handoff.md)。

| 原型页面 | 图片 |
| --- | --- |
| 完整分析、图表与结果 | [01 分析工作台](screens/01-analysis.png) |
| 新建分析与任务模板 | [02 新建分析](screens/02-new-analysis.png) |
| 执行进度、取消与追问禁用 | [03 任务执行中](screens/03-running.png) |
| 会话、受限占位与删除入口 | [04 会话历史](screens/04-history.png) |
| 管理员来源目录 | [05 数据与知识](screens/05-resources.png) |
| 按动作授予行列权限 | [06 来源授权](screens/06-grants.png) |
| 执行限额、配置修订与暂停 | [07 项目运行配置（早期截图）](screens/07-environment.png) |
| 审计员独立工作区 | [08 操作审计](screens/08-audit.png) |
| 当前 M2 mock 返回的展示 | [09 当前接口视图](screens/09-current-mock.png) |
| 撤权后隐藏历史内容 | [10 范围变化](screens/10-scope-changed.png) |
| 窄屏纵向布局 | [11 窄屏适配](screens/11-mobile.png) |
| 已有用户角色与状态管理 | [12 成员与权限](screens/12-members.png) |
| 模拟 Agent 发布与启停 | [13 模拟 Agent 版本](screens/13-agent-versions.png) |

顶部角色选择用于演示业务用户、项目管理员与审计员，正式产品根据实际 actions 和来源授权显示入口。分析页可在完整目标体验和当前 M1/M2 之间切换，也可预览排队、执行、取消、失败、超时、额度不足、无来源和权限变化状态。

本提案按 1440px 桌面宽度设计，并提供 390px 窄屏检查。当前没有选定 React 或 Vue，原型的 HTML/CSS/JavaScript 用于说明交互。正式前端建议放在仓库根目录 frontend/，按特性模块开发，详见交接文档。本次不创建生产前端工程。

## 浏览器检查和截图再生成

可选的检查脚本使用 Playwright 与本机 Chrome，不影响 Python 后端依赖。已检查来源选择、提交、取消、结果与依据切换、管理角色入口、环境暂停、脚本输入转义、页面跳转和窄屏无横向溢出。

```bash
npm install --prefix /tmp/dataagent-prototype-tools playwright --no-audit --no-fund
NODE_PATH=/tmp/dataagent-prototype-tools/node_modules node docs/prototype/check.cjs
```

默认 Chrome 路径为 macOS 的 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome。其他平台可通过 CHROME_EXECUTABLE 指定路径。脚本生成 screens/ 下的关键页面图。

当前应用已增加账号密码登录、独立工作台概览与新建分析页，默认审计员只显示审计入口；静态截图为早期视觉快照，最新入口与权限以[前端交接](frontend-handoff.md)和[身份与权限说明](../design/identity-and-permissions.md)为准。
