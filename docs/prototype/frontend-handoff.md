# 前端设计交接

静态截图保留早期视觉快照，当前入口名称、登录与工作台路由以本文及[身份与权限说明](../design/identity-and-permissions.md)为准。

第一阶段前端已落在 [frontend/](../../frontend/README.md)，接入现有 M1/M2。以下保留原型与后续目标交互契约。

本原型对应[产品总览](../design/README.md)、[M1 接入说明](../design/m1-development.md)和[M2 接入说明](../design/m2-development.md)。第一阶段围绕已实现的 M1/M2 开发，图表、文档证据和产物视图作为后续界面契约。

## 页面与导航

| 页面 | 前端建议路由 | 主要内容 | 后端阶段 |
| --- | --- | --- | --- |
| 分析工作台 | /projects/:p/analysis | 可用资源统计、最近会话、继续当前分析 | 已实现 M1/M2 |
| 新建分析 | /projects/:p/analysis/new | Agent、可用来源、问题输入、模板 | M1/M2 可接入 |
| 分析会话 | /projects/:p/conversations/:c | 成功消息、活跃 Run、进度、追问、取消 | M2 可接入 |
| 会话历史 | /projects/:p/conversations | 本人会话、受限占位、删除 | M2 可接入 |
| 我的产物 | /projects/:p/artifacts | 预览、过期、下载 | M4 待实现 |
| 数据与知识 | /projects/:p/settings/resources | 登记、状态、来源版本、授权 | M1 可接入 |
| 成员与权限 | /projects/:p/settings/members | 已有用户 ID、角色、成员状态 | M1 可接入 |
| 项目运行配置 | /projects/:p/settings/environment | 限额、模型策略、存储、状态、历史修订 | M1 可接入 |
| 模拟 Agent 版本 | /projects/:p/settings/agents | 发布 mock 版本、项目启停 | M2 可接入 |
| 操作审计 | /projects/:p/audit | 允许与拒绝的操作元数据 | M1 可接入 |

目标分析会话右栏的结果、依据、查询详情属于同一会话的局部视图。点击 Q1 定位数据结果，点击 D1 定位文档版本与页码。来源和 Agent 在建会话前可选，之后调整通过“以此范围新建”创建独立会话。用户原有会话保持原版本和来源。

项目管理员的导航与分析工作台分开，审计员默认仅显示操作审计，隐藏新建分析、工作台、历史和管理入口。管理员或审计员获得来源 query/read 权限后才增加分析导航。生产导航应根据服务端 actions 与来源授权计算，不能直接用角色名称判断所有数据权限。管理员只有配置权时不能进入他人的会话，有额外来源授权时仍可使用自己的分析空间。

## 组件拆分

| 组件 | 输入与状态 | 交互职责 |
| --- | --- | --- |
| AppShell / ProjectSwitcher | 当前项目、me、可用项目 | 切项目时清空输入、旧订阅、预览和查询缓存 |
| Navigation | 可用操作、当前路由 | 隐藏无权入口，保留项目与身份可见性 |
| AnalysisScopeBar | Agent 版本、来源、Scope | 已建会话时点击进入新建范围确认 |
| SourcePicker | workspace.sources、agent_versions | 至少选一个当前可用来源，显式选择失败不静默缩小范围 |
| ConversationThread | 成功消息、active_run | 展示成功历史与本轮输入，取消/失败轮不并入成功上下文 |
| RunProgress | Run 状态、安全步骤事件 | 只展示确实发生的操作，取消中持续观察直至终态 |
| QuestionComposer | 草稿、提交状态、活跃 Run | 校验空输入，禁止同会话并发提交，保留待恢复草稿 |
| EvidencePanel | 所选引用、证据、结果 | 目标功能，待后续接口接入；M2 mock 不生成证据 |
| ConversationList | items、next_cursor | 本人可见列表、受限占位、删除确认和分页 |
| ResourceForm / GrantEditor | 资源、授权、当前主体 | 登记与授权分两步，按单动作提交明确行列约束 |
| EnvironmentForm | 完整配置、revision、status | 保存理由、乐观并发冲突、配置历史与暂停确认 |
| RestrictedState / EmptyState | 安全错误码、当前权限 | 隐藏旧内容，提示重新选来源或联系管理员 |

建议 frontend/src 按 app、features/identity、features/environments、features/conversations、features/runs、shared/api、shared/ui 划分。后续再添加 artifacts、queries、knowledge 的视图，避免依照后端每张数据表创建一个页面。

## 现有接口映射

以下路径统一带 /v1，实际请求类型以 data_agent/schemas.py 和 OpenAPI 为准。

| 用户动作 | 接口与关键约束 |
| --- | --- |
| 加载身份与项目 | GET /me、GET /projects，项目列表有 after / limit |
| 加载个人可用空间 | GET /projects/{p}/workspace，读取 sources、actions、agent_versions |
| 选择分析范围 | POST /projects/{p}/scope，发送 source_ids，服务端返回完整 Scope 与 fingerprint |
| 创建会话 | POST /projects/{p}/conversations，发送 agent_version_id、source_ids |
| 提交问题或追问 | POST /conversations/{c}/runs，body 只有 message，必传 Idempotency-Key |
| 回看与重连 | GET /conversations/{c}、GET /runs/{r}、GET /runs/{r}/events |
| 取消 | POST /runs/{r}/cancel，queued 直接 cancelled，running 先 cancelling |
| 删除 | DELETE /conversations/{c}，202 后从列表移除并关闭当前订阅 |
| 管理来源 | GET /projects/{p}/resources、POST 同路径、PUT /resources/{r} 与 /status |
| 管理授权 | GET /projects/{p}/resources/{r}/grants、PUT 同路径、DELETE /grants/{g} |
| 管理成员 | GET /projects/{p}/members、PUT /members/{u}，添加需要已存在的用户 UUID |
| 编辑环境 | GET /projects/{p}/environment，PUT 同路径，GET /environment/revisions |
| 发布与停用版本 | POST /projects/{p}/agents，PUT /agents/{version_id} |
| 查看审计 | GET /projects/{p}/audit，只有 auditor 角色可读取 |

资源的 PUT 需要 expected_source_version，并提交名称、类型、版本和引用。密钥字段仅接收 secret_ref，不在浏览器配置数据库密码。来源授权请求发送 subject_kind、subject_id、action、effect、constraints 和可选 expires_at，UI 中的人名必须转换成真实 UUID。

环境 PUT 必须提交 expected_revision、完整 config、status 和 reason。界面即便只编辑 run_seconds，也要保留 query_seconds、max_rows、max_result_bytes、storage_ref 和 model_policy_ref 等其他已加载值。409 REVISION_CONFLICT 时重新读取最新修订，保留用户草稿供比对，不自动覆盖其他管理员的更改。原型显示的 r12 等为示例。

## 任务交互与错误

| 接口状态或错误 | 界面与输入行为 |
| --- | --- |
| 本地提交中 | 按钮防抖并保留本次幂等键，尚未得到 Run 不显示排队成功 |
| queued | 显示“排队中”，禁用追问，允许取消；保持事件订阅 |
| running | 展示安全步骤和正在执行状态，禁用追问 |
| cancelling | 显示“正在停止”，禁用重复操作，等待 cancelled 或 expired |
| succeeded | 读取最终 Run 结果和会话消息，重新启用追问 |
| failed / expired / cancelled | 显示安全原因，保留成功历史，显式再次提交使用新幂等键 |
| waiting_approval | 保留状态组件扩展位，M2 没有审批入口，首阶段不可伪造审批恢复 |
| 409 RUN_ACTIVE | 打开现有活跃 Run，不能以生成新键的方式绕过单写 |
| 409 KEY_REUSED | 网络重试沿用原键与原输入，真正的新操作使用新键 |
| 429 BUDGET_EXCEEDED | 显示额度受限并停止自动重试，可前往已有活跃任务 |
| 403 SCOPE_CHANGED | 立刻隐藏旧答案、产物和引用，关闭订阅，提供重新选择来源 |
| 404 | 使用统一不可访问页面，不暴露该会话是否属于其他用户 |
| 401 | 停止订阅与受保护读取，进入统一身份恢复流程 |
| 410 EVENT_CURSOR_EXPIRED | 读取 Run 和会话快照恢复，放弃过期游标 |
| 503 | 展示可重试状态，保留草稿与未确认提交的幂等键 |

SSE 连接最长 25 秒，客户端正常重连，带上最后消费的 Last-Event-ID。状态按事件 id 去重，不把网络连接关闭解释成任务取消。后端使用 bearer header，原生 EventSource 无法直接设置此认证头，前端可用 fetch 的 ReadableStream 处理 SSE 分块，缓冲跨块行，忽略注释心跳，正确识别空行事件分隔。重新订阅之前先关闭上一个 AbortController。

后端在已开始的 SSE 中遇到撤权会发送 stream.closed，data 只有 code，客户端据此隐藏内容或恢复身份。普通网络错误保留已有获准内容并有限退避重连，不无限自动重交 Run。每次请求由服务端重新判定权限，按钮隐藏只服务于交互。

## 当前可开发与后续补齐

当前 M2 成功结果包含 mock、text、sources。原型“当前 M1/M2”模式据此展示模拟结果，没有图表、制度页码或退款结论。“完整目标体验”模式的指标、图表、Q1、D1、CSV、PDF 和数据刷新时间均为设计夹具，需要 M4–M7 的接口后才能上线。

还有几项原型字段超出现有返回范围。

- 会话列表当前没有 title 和全文搜索，应先使用中性编号和当前页本地筛选。目标标题需要后续扩展，不能在权限不明时从旧问题推导摘要。
- 成员列表不包含完整显示名目录，前端第一阶段使用用户 ID，或后续补授权的用户目录接口。
- 资源列表没有原型中的更新时间，不应显示伪造时间；首阶段可隐藏该列。
- workspace 的 agent_versions 只列已启用版本；管理员使用 GET /v1/projects/{p}/agents 读取完整版本列表，已接入前端。
- 原型角色和项目菜单使用固定场景数据，不是实际身份切换。正式应用的身份由认证提供方确认。当前已实现账号密码登录及 HttpOnly Cookie 恢复；受信任 CLI 开通/重置账号，调试 Bearer 签发继续保留。尚无公开注册、邀请或 SSO。
- 产物页尚无现成接口。第一阶段隐藏或只展示明确的规划提示，不能伪装成下载成功。

## 视觉与适配

颜色、间距和圆角集中在 styles.css 的 CSS 变量中。主色 #17634d，侧栏 #1c3028，背景 #f6f7f3，分隔线 #e4e8e3。正文使用系统中文字体，金额采用等宽数字；上升和下降始终带数值符号。

桌面侧栏宽 218px，顶部 72px，内容区左右留白 34px。分析区为自适应会话列与 348px 详情列，窄于 1180px 时上下堆叠。760px 以下使用页头导航替代侧栏，保持证据和主要操作可达。正式组件应为错误提示建立 aria-live，为输入配置 label，为 tabs 增加方向键切换与焦点管理。原型保留原生焦点轮廓和键盘表单验证。

建议前端实现顺序为外壳与项目空间 → 新建会话与来源 → 提交/状态/SSE/取消 → 历史与撤权 → 管理配置 → 目标分析结果与证据。验收时分别使用业务用户、只有配置权的管理员和审计员，不能用全权限账号代替多身份联调。
