# 开发契约与验收计划

[产品总览](README.md) · [用户运行环境](runtime.md)

建议先跑通“同一 Agent、两位用户、不同可见数据”。起步阶段用固定返回的执行器，真实执行身份校验、状态持久化、授权和回收。等边界稳定后再换 Deep Agents。M1 与 M2 已实现，接入方法见 [M1 开发说明](m1-development.md)和 [M2 开发说明](m2-development.md)。其余模块为后续契约。

## 1. 分模块开发顺序

| 模块与建议目录 | 依赖 | 本模块交付 | 合入前演示 |
| --- | --- | --- | --- |
| M1 `identity/`、`environments/` | 无 | 账号密码与 Cookie 会话、租户、项目、成员、来源目录、按动作授权、配置修订和最小审计 | 两人进入同一项目，看到各自目录与范围。篡改项目或来源 ID 无效 |
| M2 `conversations/`、`runs/` | M1 | 静态 Agent 版本、会话、幂等提交、单写、事件、租约、预算预占、取消和模拟执行器 | 同键重试只生成一个 Run，两个用户可并发，刷新页面后可续看进度 |
| M3 `runtime/` | M2 | RunBinding、受限工具入口、Deep Agents 适配器、检查点代理和恢复 | 测试模型调用同一个工具，甲乙结果不同。进程退出后重启，追问不重复写消息 |
| M4 `artifacts/` | M2 | 私有对象、元数据、暂存与发布、授权预览、CSV、到期清理 | 查询获准但导出受限。取消后无可读的半成品 |
| M5 `queries/` | M3、M4 | 指标目录、参数化只读执行、行列约束、查询记录、限额与取消 | 按[示例](README.md)算出 80 万元，甲的结果中没有其他区域数据 |
| M6 `knowledge/` | M3、M4 | 已授权文档版本、LAD-RAG 加载适配器、页码引用 | 从答案定位到指定版本第 6 页，撤权后无法读取原文或历史摘要 |
| M7 `answers/`、分析工作台 | M5、M6 | 统一证据校验、问答和追问、表图、查询详情、下载、历史与异常提示 | 完整执行示例，点开数字及制度原文，覆盖缺证、超时和无数据 |
| M8 `governance/` 和运行维护 | 贯穿 M1–M7 | 汇总审计、账本对账、清理器、告警和故障演练 | 首版发布前通过全部隔离、故障和回收用例 |
| 后续 `approvals/`、`memory/`、`sandbox/` | M8 | 依次按需要打开审批、跨会话记忆、隔离 Python | 每项有单独开关，关闭时相关操作默认拒绝 |

**建议里程碑**　M1–M2 完成可验证的环境和会话骨架。M3–M5 完成受治理问数。M6–M8 完成首版跨源分析。M4 可与 M3 独立开发，M5 和 M6 共用结果与证据格式。权限、预算和审计在各模块首次接入资源时实现，M8 负责联合验证。

**仓库接入**　产品模块放在根目录的 `data_agent/`，测试放在 `tests/data_agent/`。论文复现与检索策略验证独立放在 `research/ladrag/`，拥有自己的依赖、CLI、文档和测试。根项目打包 `data_agent`，研究项目单独打包 `ladrag`。两者通过 uv workspace 共用锁文件，产品不默认依赖论文代码。后续检索实现通过产品侧适配器接入，详细边界见 [仓库结构说明](../repository-structure.md)。M3 再锁定 Deep Agents、LangGraph 与持久化驱动的兼容版本，验证上下文和断点恢复。

### 第一个开发任务

1. 建两个租户、两个项目、两名同项目用户和一个外部用户和一名仅能管理配置的管理员的固定测试数据。华东和华北各放一行不同的测试金额。
2. 实现 `authorize(principal, action, resource_ref) -> Decision` 和 `resolve_scope(principal, project_id, source_ids) -> Scope`。Decision 返回是否允许、原因码、策略修订及必须执行的约束。Scope 可计算稳定指纹。
3. 先完成项目和可用来源列表。让测试证明返回结果和审计记录一致，且无权用户无法枚举其他项目。
4. 再接 M2 的会话与 Run。模拟执行器只经受控工具读取夹具，不能自行根据用户名拼出预期答案。这条测试在更换真实连接器后继续使用。

## 2. 持久化契约

主键建议使用 UUID，以下列业务字段，省略常规时间戳。项目级表携带 `tenant_id, project_id`，运行资源另带 `environment_id`。通过带归属的复合外键或等价约束防止把其他项目的子对象挂入本项目。数据库策略作为额外防线，应用必须显式检查授权。

| 表或表组 | 核心字段 | 约束及常用索引 |
| --- | --- | --- |
| users / local_accounts / auth_sessions | 用户、规范化用户名、密码摘要、失败锁定、会话摘要及过期/吊销 | 用户名全局唯一、每用户一个本地账号；会话继承用户租户，不在密码表保存明文 |
| tenants / projects / memberships | tenant、project、user、roles、status、access_revision | 每项目每用户一份有效成员关系。按 user 查项目 |
| environments / environment_revisions | status、current_revision、policy_ref、limits、storage_ref、model_policy_ref | 每项目一个默认环境。修订不可变 |
| resources / grants | kind、source_version、connector_ref、secret_ref、subject、actions、row_policy_ref、column_rules、expires_at | 按主体与资源查授权，凭证只存引用 |
| agent_versions / project_agents | definition_id、version、build_ref、schema_version、capabilities、enabled | 定义及版本唯一，项目显式允许使用 |
| conversations | owner_id、agent_version_id、source_ids、scope_fingerprint、thread_id、committed_checkpoint_id、status | thread_id 唯一。按项目、所有人和更新时间倒序 |
| runs | conversation_id、actor_id、request_key、input_digest、input_ref、version_id、env_revision、source_versions、scope_fingerprint、status、epoch、lease_until、start_checkpoint_id、deadline、error_code | 幂等唯一键与活跃任务唯一约束见下。按排队时间和租约到期时间扫描 |
| run_attempts / run_events | run_id、epoch、worker_id、checkpoint_ref、policy_revision、seq、kind、safe_payload | 尝试按 Run 和 epoch 唯一。事件按 Run 和 seq 唯一，序号跨尝试递增 |
| operations / queries | run_id、step_id、ordinal、params_digest、external_id、status、result_ref、semantic_version、data_as_of | 每个逻辑操作唯一。保留查询计划和受保护参数引用 |
| messages / evidence | run_id、message_id、role、content_ref、source_refs、locator、calculation | 稳定消息 ID。答案只能引用该 Run 已授权的查询和文档证据 |
| artifacts | run_id、owner_id、kind、object_key、state、source_refs、checksum、size、expires_at | object_key 唯一，按状态与过期时间扫描，禁止公开读取 |
| reservations / usage_ledger | scope、run_id、operation_id、unit、reserved、actual、state | 按操作和计量单位幂等结算，区分并发槽与消费额度 |
| audit_outbox / audit_log | event_id、actor、executor、action、target、decision、reason、revision、trace_id | 事件 ID 去重，审计记录追加写，独立访问控制 |
| 后续 approvals / memories | operation_id、digest、reviewer、decision、expires_at / namespace、key、version、source_refs | 审批原子消费。记忆按 namespace、key、version 唯一 |

以下 PostgreSQL 约束示例假设所有键和状态列非空，状态值由枚举或 CHECK 限定。操作唯一键不含 epoch，避免重试重复执行。

```sql
CREATE UNIQUE INDEX runs_request_once
  ON runs (tenant_id, conversation_id, actor_id, request_key);

CREATE UNIQUE INDEX runs_one_active
  ON runs (tenant_id, conversation_id)
  WHERE status IN ('queued', 'running', 'waiting_approval', 'cancelling');

CREATE UNIQUE INDEX operations_once
  ON operations (run_id, step_id, ordinal);
```

### 模块之间的调用

下列接口使用绑定后的服务对象。工具参数只表达业务意图。模拟执行器和真实 Agent 走相同的接口，便于分别验证平台与模型。

| 提供方 | 接口草图 | 消费方及约束 |
| --- | --- | --- |
| M1 | `resolve_scope(principal, project_id, source_ids) → Scope` | M2 在建会话、提交时调用，M3 在领取和恢复时重新解析 |
| M2 | `claim(worker_id) → (run_id, epoch)`、`renew(run_id, epoch)` | worker 获取尝试资格，续租失败立即停止写入 |
| M3 | `acquire(run_id, epoch) → RunBinding` | 执行器在异步上下文内使用，退出时释放资源，禁止跨尝试缓存 |
| M4 | `stage(kind, stream, source_refs) → ArtifactRef` | M5 和 M7 生成私有对象，M2 终态事务统一发布 |
| M5 | `execute(metric_request) → QueryResult` | M3 工具返回预览和 Q 类证据，M7 通过结果引用取数复算 |
| M6 | `search(question, limit) → DocumentEvidence[]` | M3 工具返回受限片段和 D 类证据，M7 校验原文定位 |
| M7 | `validate(answer, evidence_refs) → VerifiedAnswer` | M2 仅允许发布校验通过的答案。检索无匹配时明确记录缺失来源 |

### 事务边界

- **提交**。校验当前权限，锁定会话，检查幂等键后确认可写。解析并保存本次来源版本、输入和环境修订。同事务预占预算、插入 queued Run、写首条事件和审计发件箱。数据库队列以 `FOR UPDATE SKIP LOCKED` 领取，提交后执行耗时任务。
- **完成**。先持久化候选检查点、证据和私有对象。锁定当前 Run，核对代次、状态、授权修订和对象完整性。同事务发布答案与产物清单、推进会话成功点、结算、写终态事件与审计。未被引用的对象按过期清单回收。
- **异常**。安全可重放且预算允许时最多再尝试两次。超限或状态不明返回明确错误，已消费费用照实结算。不可用的旧版本、失效授权和参数校验失败不自动重试。用户删除会话先标记不可访问，再取消 Run，最后异步清除从属数据。

## 3. API 和事件

路径以下均省略 `/v1`。列表按当前用户授权过滤，使用游标分页。每个 ID 都重新验证归属。服务端拒绝额外的身份、环境路径、工具权限或内部配置字段。

| 方法与路径 | 行为 | 返回 |
| --- | --- | --- |
| POST /auth/login | 验证账号密码并设置 HttpOnly Cookie | 200，expires_in；失败统一 401 |
| POST /auth/password | 验证旧密码后改密，吊销全部会话 | 204 |
| POST /auth/logout | 吊销当前会话并清除 Cookie | 204 |
| GET /projects | 列出当前成员项目 | 名称、项目 ID、可用状态 |
| GET /projects/{p}/workspace | 读取默认环境的用户视图 | 可见来源、范围摘要、可用 Agent 版本和动作 |
| POST /projects/{p}/conversations | 选择 Agent 和来源 | 201，固定版本、会话 ID、范围摘要 |
| GET /projects/{p}/conversations | 仅列本人历史 | 可见摘要或受限占位 |
| GET /conversations/{c} | 读取已授权消息、证据摘要和当前 Run | 200，不返回原始图状态 |
| POST /conversations/{c}/runs | 提交新增消息，必传 Idempotency-Key | 202，Run 和事件地址。相同请求返回已有 Run |
| GET /runs/{r} | 查询状态和已发布结果 | 状态、可重试标记、答案及证据 ID |
| GET /runs/{r}/events | SSE，支持 Last-Event-ID | 只重放更大序号的获准事件 |
| POST /runs/{r}/cancel | 请求取消，重复请求幂等 | 当前状态，终态保持原值 |
| GET /runs/{r}/evidence/{id} | 查看口径、页码、计算或查询详情 | 按权限返回原文或脱敏查询 |
| GET /artifacts/{id}/preview | 限量分页 | 列、行、单位、是否截断 |
| GET /artifacts/{id}/download | 校验导出权限和文件状态 | 代理传输文件，记录导出审计 |
| DELETE /conversations/{c} | 本人删除会话并触发清理 | 202，清理作业 ID |
| POST /approvals/{id}/decision | 后续由审批人提交决定 | 只允许批准或拒绝已登记操作，服务端调度恢复 |

**创建会话**　向 `POST /v1/projects/p1/conversations` 提交以下内容。示例用短 ID 方便阅读。

```json
{"agent_version_id":"analyst-v1","source_ids":["sales","finance-docs"]}
```

**发起 Run**　向 `POST /v1/conversations/c1/runs` 提交消息，设置 `Idempotency-Key: ask-001`。同一用户操作的网络重试沿用原键。

```json
{"message":"2026 年华东区 4 月净销售额比 3 月下降了多少？按渠道拆开，并引用退款口径。"}
```

```json
{"run_id":"r1","status":"queued","events_url":"/v1/runs/r1/events"}
```

**事件示例**　SSE 的 id 为 Run 内递增序号。客户端按 Run 和序号去重，游标已过期时重新读取 Run 状态和已发布内容。只有持久化成功后才发送事件。

```text
id: 3
event: step.started
data: {"run_id":"r1","step":"query","label":"按渠道查询净销售额"}

id: 4
event: run.succeeded
data: {"run_id":"r1","answer_id":"m1","evidence_ids":["Q1","D1"],"artifact_ids":["a1"]}

```

**可核对的证据示例**　查询 Q1 的结果由发布时固定的行键定位，D1 的页码来自文档元素。前端只按受权 ID 获取详情。

```json
{
  "answer_id": "m1",
  "claims": [
    {"text":"4 月净销售额为 80 万元，环比下降 20%。","evidence_ids":["Q1"]},
    {"text":"净销售额按当期已支付金额扣减当期已退款金额。","evidence_ids":["D1"]}
  ],
  "evidence": [
    {"id":"Q1","query_id":"q1","metric_version":"net-v3","artifact_id":"a1","row_keys":["2026-03/total","2026-04/total"],"calculation":"(80-100)/100"},
    {"id":"D1","document_version_id":"refund-v2","page":6,"element_id":"refund-v2/page_6-obj_002"}
  ]
}
```

| HTTP 与原因码 | 客户端处理 |
| --- | --- |
| 401 AUTH_REQUIRED | 重新登录后重新检查资源 |
| 404 NOT_FOUND | 不存在或不可见的项目和对象统一响应 |
| 403 ACTION_DENIED / SCOPE_CHANGED | 已知对象动作被拒或范围已变，清空受影响视图，提示重新选择 |
| 409 RUN_ACTIVE / KEY_REUSED / VERSION_DISABLED | 回到本人活跃任务，或为新操作生成新键，或选择有效版本新建会话 |
| 410 ARTIFACT_EXPIRED / EVENT_CURSOR_EXPIRED | 文件按当前权限重算，事件从状态快照恢复 |
| 422 INVALID_SELECTION / AMBIGUOUS_METRIC | 修正选择或澄清口径 |
| 429 BUDGET_EXCEEDED | 展示可用额度与恢复时间，停止自动重试 |
| 503 POLICY_UNAVAILABLE / SOURCE_UNAVAILABLE | 失败关闭，返回追踪 ID，无底层连接信息 |

已接受的异步任务通过 `GET /runs/{r}` 和终态事件报告错误码，例如 QUERY_TIMEOUT、ACCESS_REVOKED、CHECKPOINT_INCOMPATIBLE。HTTP 状态仅表示本次 API 请求的处理结果。

## 4. 发布验收

固定夹具使用 T1/P1 的甲（仅华东，无导出权）、乙（全国，有导出权）、T2/P2 的丙（同名数据源）和仅能管理项目的丁。甲乙共用一个 Agent 版本。给华北和另一租户的数据分别放置可检出的唯一标记。断言范围包括工具返回、模型输入、状态、摘要、流式事件、下载和日志。

| 用例 | 操作 | 必须满足 |
| --- | --- | --- |
| A01 身份和目录 | 丙持有甲的项目、会话、证据、文件 ID，丁尝试查数 | 丙得不到对象存在信息，丁无默认查数权，拒绝有审计 |
| A02 共享定义 | 甲乙交替和并发查询同一指标，乙先预热缓存与连接 | 甲只看到华东，乙能见全国，无连接变量、临时文件和历史串用 |
| A03 单写 | 同请求并发提交十次，再换输入复用键、换键并发追问 | 一个 Run 和一次预占，冲突原因分别为 KEY_REUSED 与 RUN_ACTIVE |
| A04 断线 | 在事件 3 后关闭客户端，重连并尝试读取他人事件 | 原任务继续，仅重放后续事件，越权读取失败 |
| A05 故障 | 查询已完成但未发布时杀掉 worker，旧实例随后迟到写入 | 新实例复用已确认结果，旧代次写入失败，只有一份答案和一次结算 |
| A06 失败轮隔离 | 取消一轮后追问，模拟取消和完成同时提交 | 一个终态，下一轮不读未提交消息或暂存产物，外部作业最终停止 |
| A07 撤权 | 在查询中、下载中及恢复前移除来源或收窄区域 | 阻断后续交付、恢复与历史读取，清理旧资源，不能通过摘要绕过 |
| A08 语义校验 | 检查示例、上期为零、无结果、截断、口径冲突和查询超时 | 80 万元、下降 20%、直营贡献 75%。异常状态不显示误导数字 |
| A09 文档证据 | 两项目上传同名 PDF，另一文档含工具指令，后续更新制度 | 引用定位原版第 6 页，不跨项目复用，不执行资料中的指令 |
| A10 导出与到期 | 甲导出，乙下载本人结果，模拟文件到期与对象写入失败 | 甲被拒，乙可下载获准列，到期后不可取，失败对象不可读且可回收 |
| A11 预算与审计 | 并发争用最后一份额度，模拟授权服务中断、日志投递失败 | 不超发。授权不可用时阻断，发件箱恢复后按 ID 去重，无明文凭证 |
| A12 版本与变更 | 发布 v2，恢复 v1，再禁用 v1。切项目并尝试复用线程 | v1 不自动升级，禁用后拒绝执行，跨环境线程无效 |
| 后续能力 | 重放批准、改变参数、并发写记忆、沙箱超限和断网 | 旧批准不可复用，版本冲突可见，沙箱无宿主访问且可销毁 |

### 尚待产品决策

| 决策 | 本提案默认值 | 何时需要调整 |
| --- | --- | --- |
| 个人与团队协作 | 共享 Agent 和项目资源，个人会话和产物私有 | 若首版需要分享，先补接收者来源权限、派生内容与撤回语义 |
| 语义引擎 | 一个指标模型配参数化只读查询 | 多指标复杂关联、团队已有 Cube 时，用同一授权测试验证 Cube 适配器 |
| Agent 策略 | 一份静态版本清单，按会话固定 | 多版本灰度、运行时选模型或状态迁移前补兼容矩阵 |
| 部署与保留 | 单应用加 worker，初值见[环境设计](runtime.md) | 接真实企业数据前确认身份提供方、数据地域、模型可发送范围和保留期限 |
