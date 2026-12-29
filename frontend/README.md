# DataAgent Web

React + TypeScript + Vite 的第一阶段产品前端，直接调用 M1/M2 API。当前提供项目空间、来源选择、会话与 Run、历史、来源授权、成员、项目运行配置修订、模拟 Agent 版本及审计。界面沿用产品原型的配色与布局，结果展示为后端实际返回的 mock 数据。

## 开发启动

使用 Node.js 22.12 及以上版本，在仓库根目录执行。

```bash
uv sync --frozen --extra dev
uv run alembic upgrade head
uv run uvicorn data_agent.api:create_app --factory --host 127.0.0.1 --port 8000
```

另一个终端启动前端。

```bash
cd frontend
npm ci
npm run dev
```

浏览器访问 http://127.0.0.1:5173 。开发服务通过 `/v1` 代理到 `http://127.0.0.1:8000`，可通过启动 Vite 时的 `DATA_AGENT_API_TARGET` 修改后端地址。

使用账号密码登录。已有用户先由受信任运维执行 `uv run data-agent set-password --user-id <用户 UUID> --username <账号>`，在隐藏提示中输入并确认 12–128 字符密码。迁移 0003 增加本地账号，旧用户及项目权限保留，不自动设置通用默认密码。本地四类演示账号参见 [体验说明](../docs/local-demo.md)。

登录会话通过 HttpOnly、SameSite=Strict 的 Cookie 保存，刷新通过 `/v1/me` 恢复，前端不读取令牌，也不写浏览器存储。登录会话有效 1 小时；退出吊销当前会话，改密吊销全部会话。当前尚无公开注册、邀请、邮件找回和企业 SSO。登录规则和 CLI 重置见[身份与权限说明](../docs/design/identity-and-permissions.md)。

后台任务需要独立 worker，另一个终端在仓库根目录运行。

```bash
uv run data-agent worker --fixtures /path/to/fixtures.json
```

未启动 worker 时任务保持 queued，前端不会自动伪造完成结果。来源和用户配置参见 [M1 说明](../docs/design/m1-development.md)，fixtures 格式参见 [M2 说明](../docs/design/m2-development.md)。管理员可先通过前端创建项目、登记来源、添加已有用户、授予 discover/query 或 read，再发布模拟版本。已有项目的管理员可进入管理导航，其他用户只能看到服务端授权的功能。

## 源码位置

- `src/app/` 承载应用外壳、上下文和导航，按身份与项目卸载旧页面状态。
- `src/features/conversations/` 承载工作台概览、来源选择、会话、追问、历史和删除。
- `src/features/identity/` 承载账号密码登录与改密。
- `src/features/runs/` 承载认证 SSE、重连、退避和订阅生命周期。
- `src/features/environments/` 承载来源、授权、成员、环境和 Agent 管理。
- `src/shared/api/` 提供类型、API 客户端、统一安全错误和分块 SSE 解析器。
- `src/shared/ui/` 提供通用页面、反馈、表格和徽标。

应用壳和认证恢复在 app，会话客户端在 shared/api，`features/identity/` 实现账号密码登录及改密。

每次网络重试沿用原输入与 Idempotency-Key。运行中禁止并发追问，断开订阅不取消任务。完成、失败或取消后的当前 Run ID 保留在 URL 查询参数中，以便刷新后恢复状态。会话列表缺少服务端标题时显示中性编号。待接入的图表、文档引用和下载入口不会显示虚构业务结果。

SSE 支持 UTF-8 分块、CRLF、多行 data、Last-Event-ID、重复事件去重、stream.closed 和 25 秒后的重连。事件连接失败时保留状态轮询，网络恢复不会重新提交问题。会话每 3 秒重新校验一次，项目空间每 5 秒重新加载。受限错误会立即隐藏已加载内容。切项目会卸载订阅和旧视图，未发送草稿只存于当前页面。

分析工作台 `/projects/:p/analysis` 展示可用资源与最近会话，“继续当前分析”回到原会话；“新建分析” `/projects/:p/analysis/new` 打开空白编辑页，发送才创建会话。默认审计员只显示操作审计，有额外来源读取授权才增加分析导航。

## 配套 API

身份增加 `POST /v1/auth/login`、`POST /v1/auth/password`，`GET /v1/me` 增加 display_name 与 username。Cookie 写操作与登录携带 `X-Requested-With: DataAgent`。密码账号需要 0003 迁移；原 Bearer 接口仍兼容可信联调脚本。

为支持完整编辑和刷新后查看停用版本，另有两个只允许项目管理员访问的读取接口。

- `GET /v1/projects/{p}/resources/{r}` 返回资源配置及引用，返回 secret_ref 的名称，不返回密钥。
- `GET /v1/projects/{p}/agents` 返回项目所有版本，包括停用版本，支持 after / limit。

“项目运行配置”表单发送完整 config 和 expected_revision，409 冲突时保留草稿，用户确认后才读取新修订。资源编辑发送读取到的 expected_source_version。授权表单支持 JSON 行列约束、显式拒绝与到期时间，按一个主体和一个动作保存。

## 验证与构建

```bash
npm test
npm run build
npm run format:check
npx playwright install chromium
npm run test:e2e
```

macOS 可使用已有 Chrome 避免另行安装浏览器。

```bash
CHROME_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e
```

端到端测试自动启动隔离 SQLite、真实 FastAPI、模拟 worker 和 Vite，为固定角色生成随机密码并通过真实登录请求进行验证。不会访问开发数据库。测试凭据临时写到被忽略的 test-results 下，服务退出后删除。端口 18000、15173 应空闲。

构建产物在 `frontend/dist/`。部署时同源提供静态资源，将 `/v1` 转发到 FastAPI，并将其他前端路径回退到 index.html。Vite 的开发代理不包含在构建产物中。HTTPS 部署设置 `DATA_AGENT_COOKIE_SECURE=1`，确保 Cookie 只经 HTTPS 发送；前端与 API 使用同源，不开放跨域认证。SSE 代理应关闭缓冲并允许至少 25 秒连接时长。此版本使用当前 M2 模拟执行器，尚未接入真实模型、文档证据或产物下载。
