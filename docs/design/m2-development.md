# M2 会话与 Run 管理

前端已使用 M1 账号密码及 Cookie 会话，SSE 同样验证 Cookie 或 Bearer，并在每批事件重验会话有效性。分析工作台 `/analysis` 展示概览，`/analysis/new` 为独立空白编辑页；发布的“模拟 Agent 版本”均使用 mock-v1，不改变模型或工具行为。详见[身份与权限说明](identity-and-permissions.md)。

M2 已接入 M1 的主体认证、项目成员校验、Scope、环境修订和审计，提供持久化任务队列与独立模拟 worker。真实 Deep Agents 的装配和 checkpoint 恢复留给 M3。模拟执行器不调用模型或企业数据库，其返回明确标记为 mock。

## 启动和联调

在已完成 M1 初始化的仓库中应用增量迁移。API 与 worker 使用相同的 DATA_AGENT_DATABASE_URL。

```bash
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn data_agent.api:create_app --factory --host 127.0.0.1 --port 8000
```

在另一个终端启动 worker。fixtures 是受信任的本地 JSON，将资源 UUID 映射到测试行。没有配置时返回空测试结果。

```bash
uv run data-agent worker --fixtures fixtures.json
uv run data-agent worker --fixtures fixtures.json --once
```

```json
{
  "11111111-1111-4111-8111-111111111111": [
    {"region": "华东", "amount": 80, "private": "不应返回"},
    {"region": "华北", "amount": 123456, "private": "其他区域标记"}
  ]
}
```

通过项目管理员调用 `POST /v1/projects/{p}/agents` 发布静态模拟版本，可提供 name 和 version。相同租户、名称和版本复用已有版本，不覆盖构建内容。服务端固定 build_ref 为 mock-v1，用户不能指定 Python 模块或执行代码。workspace 会返回项目已启用的版本。管理员通过 `PUT /v1/projects/{p}/agents/{version_id}` 设置 enabled，停用立即阻断新执行。会话固定原版本，历史读取不因停用而自动升级。

用户先创建会话，再提交 Run，所有请求使用 M1 bearer token。

```text
POST /v1/projects/{p}/conversations
{"agent_version_id":"<版本 UUID>","source_ids":["<来源 UUID>"]}

POST /v1/conversations/{c}/runs
Idempotency-Key: ask-001
{"message":"按渠道分析本月销售额"}
```

提交返回 202 和 run_id、status、events_url。网络重试沿用原幂等键，继续追问使用新键。输入仅允许 message，不能指定身份、线程、执行器或权限。

## 数据表和事务

[0002 增量迁移](../../migrations/versions/0002_m2_conversations_runs_leases_events_and_.py) 增加八张表，不修改 M1 的既有表。

| 表 | 关键字段与约束 |
| --- | --- |
| agent_versions | 租户、名称、版本、构建、状态格式和 enabled，租户内名称与版本唯一 |
| project_agents | 项目启用的 Agent 版本，复合外键保证同租户，项目版本对唯一 |
| conversations | 所有人、项目、环境、固定版本、来源集合、范围指纹、内部 thread UUID、删除状态 |
| runs | 发起人、会话、轮次、输入与摘要、幂等键、环境修订、来源快照、状态、租约代次、截止时间、结果和事件游标 |
| run_attempts | Run、代次、worker、结束状态和时间，Run 内代次唯一 |
| run_events | Run、严格递增序号、白名单类型与安全负载，Run 内序号唯一 |
| messages | 仅已成功 Run 的用户和助手消息，每 Run 每个角色唯一 |
| reservations | 用户和项目并发槽的预占与释放，每 Run 每类预占唯一 |

Run 的复合外键验证租户、项目、环境、发起人、会话和 Agent 版本一致。会话内 turn 唯一，成功消息按 turn 排序。同会话的非终态 Run 使用 PostgreSQL 和 SQLite 部分唯一索引强制最多一条。业务请求幂等唯一键为租户、会话、发起人和 request_key。

提交在同一事务内完成鉴权、幂等查重、单写检查、Run 创建、并发槽预占、首条事件与审计。相同键和输入返回原 Run，不重新预占。相同键且输入不同返回 KEY_REUSED，新键遇到活跃任务返回 RUN_ACTIVE。按项目串行化状态变更，用户行锁保护跨项目配额。默认每用户最多 2 个活跃 Run，每项目 8 个，queued 状态也占槽。M2 预占的是并发资源，模型费用和查询消耗由后续执行模块接入。

SQLite 使用 BEGIN IMMEDIATE 作为数据库级写锁，跨 API 和 worker 进程生效。PostgreSQL 使用项目行锁，worker 对锁定的项目使用 SKIP LOCKED，避免重复领取与长时间互等。所有事务在返回 HTTP 或发布事件之前提交。SSE 等待期间没有数据库事务或连接占用。

## 状态与恢复

| 当前状态 | 可进入状态 |
| --- | --- |
| queued | running、cancelled、expired、failed |
| running | waiting_approval、succeeded、failed、cancelling、queued、expired |
| waiting_approval | queued、cancelled、expired、failed |
| cancelling | cancelled、expired |
| succeeded、failed、cancelled、expired | 终态，不可再次转换 |

[状态机](../../data_agent/runs/state.py) 集中验证转换。审批状态保留在状态契约中，M2 不提供进入审批、批准或恢复审批的公开接口，模拟 worker 不会进入该状态。完整审批与对应预算重获由后续审批模块实现。

领取写入递增 epoch、worker、执行尝试和最多 30 秒的租约，受原 Run 截止时间约束。每次续租和完成都验证状态、代次、租约、当前主体、成员关系、来源范围和版本启用状态。到期租约先被隔离，再重排队，最多执行三次。epoch 是写入资格的代次，不等同于尝试次数，撤销与恢复也会递增。

mock worker 只执行可重放的测试数据读取。进程在完成事务前退出时可以重放，同一 Run 只发布一份结果与一组消息。它逐来源使用 M1 当前行约束、列约束和脱敏规则处理夹具，不能根据用户名字返回预设答案。未来有外部副作用的工具需要 M3/M5 的操作去重与外部作业状态核对，不应直接套用模拟重放逻辑。

queued Run 取消后立即终结。running Run 进入 cancelling，同时使旧 epoch 失效，worker 扫描后确认 cancelled 并释放预占。取消与成功由同一数据库锁序决定，先提交的终态保留。断开事件流不会取消 Run。默认截止时间从接受请求开始计时，使用提交时环境的 run_seconds，排队时间计入限额。worker 周期扫描队列、过期租约、截止时间和授权变化，授权失效时终结任务且不发布结果。

## 查询、取消和事件流

| 接口 | 行为 |
| --- | --- |
| GET /v1/projects/{p}/conversations | 本人会话游标分页，范围变化时返回无业务内容的受限占位 |
| GET /v1/conversations/{c} | 成功消息与活跃 Run，失败和取消轮的消息不进入成功历史 |
| POST /v1/conversations/{c}/runs | 幂等提交问题或追问 |
| GET /v1/runs/{r} | 当前状态、已发布结果、安全错误码与事件地址 |
| POST /v1/runs/{r}/cancel | 幂等取消，终态保持原值，数据撤权后本人仍可取消 |
| GET /v1/runs/{r}/events | SSE，支持 Last-Event-ID 和 follow=false 的有限重放 |
| DELETE /v1/conversations/{c} | 立即阻断读取，取消活跃任务，登记持久删除标记供 worker 清理 |

会话本人权限在每个接口重新校验，同项目的其他成员和管理员也不能读取其内容。成员被移除后返回 404。数据范围变化时读取和提交返回 SCOPE_CHANGED。事件流在发送每批内容前重新认证 bearer token 并解析当前 Scope，身份过期、撤销、数据撤权或会话删除时发送 stream.closed 控制事件并关闭。该事件只包含安全原因码。

SSE 的 id 为 Run 内跨尝试递增序号。客户端按 Run 和序号去重，重连传入最后处理的序号。无新事件时发送注释心跳。连接最多保持 25 秒，随后由客户端重连。客户端掉线不影响 worker。无效游标返回 422，保留期外或早于 event_floor 的游标返回 410，客户端改为 GET Run 读取快照。M2 拒绝重放超过 24 小时的事件，物理过期事件清理由后续治理模块接入。

```text
id: 1
event: run.queued
data: {"run_id":"r1","status":"queued"}

id: 2
event: run.running
data: {"run_id":"r1","status":"running"}
```

事件只允许受控的状态、步骤、标签和错误码，不含输入正文、模型推理、原始工具结果或完整查询数据。最终结果由 Run API 按当前权限获取。SSE 使用 [StreamingResponse](https://fastapi.tiangolo.com/advanced/custom-response/#streamingresponse)，领取锁使用 [PostgreSQL 行锁与 SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html)。

删除会话返回的 cleanup_job_id 对应持久化删除标记的会话 UUID。worker 在活跃任务终结后清除输入、结果、消息、事件和来源集合，保留用于幂等、状态和审计的最小执行元数据。API 入口从删除事务提交起即不可访问，清理不依赖客户端在线。

## 验证

```bash
uv run ruff check data_agent tests/data_agent migrations
uv run pytest -q
uv build
```

测试覆盖完整问答与追问、跨租户及同项目越权、十次并发幂等提交、单写索引、配额、双 worker 抢占、租约续期与恢复、旧代次写入、三次重试上限、取消与完成竞争、发布前撤权、事件重放与游标、断线不取消、真实 HTTP SSE 连接中撤权、版本禁用、会话清理和全部合法/非法状态转换。

既有迁移往返和 schema 差异测试自动覆盖 0001 → 0002。CI 的 PostgreSQL 16 作业同样运行 M2 测试。本机验证基于 SQLite，PostgreSQL 的实际执行仍需 CI 环境验证。
