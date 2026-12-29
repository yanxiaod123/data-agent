# 本地完整体验环境

当前体验环境使用独立数据库 data/demo/platform.sqlite，不修改仓库根目录的 data-agent.db。项目、成员、授权与会话保留在该数据库中，重复 prepare 不会重置权限或清除历史。

## 访问与账号

- 前端 http://127.0.0.1:5173
- 后端文档 http://127.0.0.1:8000/docs
- 账号凭据及用户 UUID 位于 [data/demo/accounts.md](../data/demo/accounts.md)，该文件被 Git 忽略且仅当前用户可读。
- 当前项目和资源 UUID 位于 data/demo/manifest.json，数据夹具位于 data/demo/fixtures.json。

| 账号 | 项目权限 | 销售数据范围 | 字段权限 |
| --- | --- | --- | --- |
| 华东分析师 east | 个人分析与历史 | 华东 4 行 | 负责人 owner 脱敏，不含 internal_note |
| 全国分析师 national | 个人分析与历史 | 华东、华北共 8 行 | 负责人可读，不含 internal_note |
| 配置管理员 admin | 来源、成员、授权、项目运行配置、模拟 Agent 版本 | 无默认数据访问权 | 可管理配置与引用，不能读他人会话 |
| 审计员 auditor | 查看操作元数据 | 无默认数据访问权 | 不可管理来源，不可读他人会话 |

使用账号密码登录，初始用户名与随机密码位于账号文件（机器可读版本为 data/demo/logins.json），文件权限为 600。密码登录的会话有效 1 小时，刷新页面恢复登录；退出或过期后重新登录，无须 renew。顶栏“修改密码”会吊销该账号所有既有会话；初始密码文件不会随改密更新。

同源浏览器标签页共享登录 Cookie。多身份同时对照请使用不同浏览器或独立浏览器配置，不能只开普通标签页。普通窗口与独立无痕会话可分别体验两个身份。

## 按顺序体验

1. 打开账号文件中的项目入口，输入华东账号与密码；在工作台点击“新建分析”。选择“体验分析助手 v1”和“销售月报 · 演示数据”，输入“展示当前授权范围内的销售月报数据”。
2. 发送后观察 queued → running → succeeded。演示 worker 领取后等待约 4 秒，便于查看状态。在 running 时点“取消任务”会先进入 cancelling，再由 worker 确认 cancelled。
3. 完成后查看数据表，华东账号只有 4 行，owner 为 `***`。继续追问创建新的 Run，使用同一会话范围。会话历史中已有系统联调创建的成功示例，可立即打开查看。
4. 用另一浏览器配置登录全国账号，重复提问，可看到两地区的 8 行数据。两位用户不能互读对方会话，即使知道 ID 也会返回 404。
5. 用管理员账号进入“数据与知识 → 管理授权”。用账号文件中的华东用户 UUID 找到 query 动作，点击编辑，将 effect 改为 deny 并保存。在华东账号的浏览器中观察旧内容被隐藏，以及新提交被拒绝。
6. 回到管理员浏览器，把同一 query 动作恢复为 allow，保留原行列约束。账号文件附有可直接恢复的 JSON。重新打开或新建华东会话检查权限已恢复。不要给角色 analyst 增加额外授权来绕过这次测试。
7. 用审计员账号进入“操作审计”，核对 run.submit、run.succeeded、grant.write 等操作及访问拒绝。管理员本身没有审计读取权限。
8. 切换“产品运营（空项目）”，检查旧分析和来源不再显示。该项目用于测试空状态，没有数据源或 Agent。

数据单位为万元。华东 3 月直营/经销分别为 60/40，4 月为 45/35；华北 3 月为 40/20，4 月为 70/50。

当前模拟执行器根据服务端权限返回固定夹具，不按自然语言执行 SQL、筛选月份或计算分析结论。这里验证提问、任务执行、历史、取消、数据隔离与权限管理的完整流程。

## 准备、重启与调试会话

可在仓库根目录一键准备并启动后台服务。该命令保留已有项目、会话和授权，为尚未开通的演示用户建立账号、保留已配置密码，续签 API 调试会话，并复用已经启动的同一体验环境。

```bash
uv run python scripts/start_demo.py
```

后端、前端与 worker 的日志分别位于 data/demo/api.log、frontend.log、worker.log，进程 ID 保存在 data/demo/services.json。命令发现端口被其他环境占用时会停止启动，不会终止未知进程。


在仓库根目录首次准备或恢复环境。

```bash
uv run python scripts/demo.py prepare
```

分别在独立终端运行后端、worker 和前端。前端仍使用现有的默认 8000 端口代理。

```bash
uv run python scripts/demo.py api
uv run python scripts/demo.py worker
npm --prefix frontend run dev -- --port 5173 --strictPort
```

API 验证脚本仍使用独立的 24 小时 Bearer 调试会话；过期后可续签。前端账号密码不需要续签。

```bash
uv run python scripts/demo.py renew
```

renew 自动迁移数据库，为缺少本地账号的演示用户开通初始密码，并续签 24 小时调试会话；不会重置现有密码、项目数据或授权。API 调试凭据只写入 sessions.json，不再用于前端粘贴登录。

忘记密码时使用运维 CLI，明确指向演示数据库，并使用 accounts.md 中对应的用户 UUID。隐藏提示输入新密码，此操作吊销该用户所有会话。

```bash
DATA_AGENT_DATABASE_URL="sqlite:///$(pwd)/data/demo/platform.sqlite" uv run data-agent set-password --user-id <UUID> --username demo.east
```

已有账号而本地初始密码文件丢失时不会自动重置密码，使用原密码或上述命令重置。浏览器验证脚本读取 logins.json 的初始密码；如已改密，需要在本机私密文件中同步测试用密码，或直接手动体验。

## 验证

启动服务后可运行以下检查。它们会创建示例会话和运行记录，便于用户回看，不重置授权。

```bash
uv run python scripts/verify_demo.py
node frontend/scripts/check_demo.cjs
```

前者通过前端代理验证两位分析师的结果、完整任务状态、SSE、历史、取消与角色边界。后者使用真实浏览器核对四类账号的页面与数据，并把截图写入被忽略的 data/demo/ 目录。首次使用需先 npm --prefix frontend ci，浏览器默认使用本机 Chrome，可通过 CHROME_EXECUTABLE 覆盖。

如果手动修改了权限或停用了 Agent，验证脚本可能按预期失败。按业务意图恢复后再运行，prepare 不会替用户重置这些修改。
