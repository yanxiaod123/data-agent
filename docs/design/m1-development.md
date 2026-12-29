# M1 用户身份与运行环境

M1 已实现数据库迁移、账号密码、身份会话、项目与成员、默认环境、资源登记、授权、用户工作区和审计。接入位置为 [data_agent](../../data_agent/)，已有 LAD-RAG 包继续独立使用。M2 可以直接调用授权服务和范围解析服务。

## 启动与身份初始化

使用 Python 3.10 及以上版本，从仓库根目录执行。默认数据库为当前目录的 SQLite 文件，适合本地开发。PostgreSQL 使用同一迁移和 ORM，设置 `DATA_AGENT_DATABASE_URL=postgresql+psycopg://...` 即可切换。运行服务前显式迁移，应用启动不会自动创建表。

```bash
uv sync --extra dev
uv run alembic upgrade head
uv run data-agent bootstrap --tenant 示例企业 --subject owner-subject --name 项目管理员
```

保存命令返回的 `tenant_id` 和 `user_id`。受信任的运维入口可以继续创建用户、签发最长一天的会话和撤销会话。

```bash
uv run data-agent create-user --tenant-id <tenant_id> --subject analyst-subject --name 分析师
uv run data-agent set-password --user-id <user_id> --username <username>
uv run data-agent issue-session --user-id <user_id> --ttl 3600
uv run data-agent revoke-sessions --user-id <user_id>
uv run uvicorn data_agent.api:create_app --factory --host 127.0.0.1 --port 8000
```

业务前端使用账号密码登录，set-password 以隐藏输入开通或重置密码。0003 迁移增加 local_accounts；已有用户需开通账号后才能密码登录。密码使用 Argon2id 保存，登录返回 1 小时 HttpOnly Cookie，刷新恢复、退出吊销、改密吊销全部会话。Cookie 写操作和登录需 `X-Requested-With: DataAgent`，HTTPS 部署设置 `DATA_AGENT_COOKIE_SECURE=1`。用户名、锁定规则及错误约定见[身份与权限说明](identity-and-permissions.md)。

CLI 签发 bearer token 的联调方式仍可使用，签发时只输出一次，数据库保存摘要，API 使用 `Authorization: Bearer <token>`。每次认证检查会话、用户和租户状态，不接受用户或租户身份请求头。CLI 依赖操作员的数据库权限，不提供公开注册或令牌签发 API。企业 SSO 尚未接入。
启动后在 [OpenAPI 页面](http://127.0.0.1:8000/docs) 填入 bearer token 进行联调。创建租户和首位管理员后，通过以下顺序配置一个可访问的项目。

1. `POST /v1/projects` 创建项目及默认环境，创建者自动成为项目管理员。
2. `PUT /v1/projects/{p}/members/{user_id}` 添加本租户用户，设置项目角色。
3. `POST /v1/projects/{p}/resources` 登记数据集或知识库，只接受连接器与密钥的引用，不接受连接串或密钥正文。
4. `PUT /v1/projects/{p}/resources/{r}/status` 设为 active，允许进入授权目录。
5. `PUT /v1/projects/{p}/resources/{r}/grants` 分别授予 discover 与 query 或 read。导出另授 export。
6. 用分析师的会话调用 workspace 和 scope，核对其可见来源、动作与范围。

资源 active 在 M1 表示目录已启用。M1 不连接企业数据源。M5/M6 接入执行器时必须验证连接器能够执行全部行列约束、只读限制和数据源授权，通过检查后才允许查数或检索。

## 表结构

[初始迁移](../../migrations/versions/0001_m1_identity_environments_and_.py) 是可独立执行和回退的固定 schema。[ORM 模型](../../data_agent/models.py) 描述当前结构。主键为服务端生成的 UUID。

| 表 | 内容与数据库约束 |
| --- | --- |
| tenants | 租户名称、启用状态 |
| users | 租户内外部身份、显示名、租户角色和状态，外部身份在租户内唯一 |
| local_accounts | 用户唯一、全局唯一的规范化用户名、Argon2id 摘要、失败次数、锁定与改密时间；复合外键保证同租户 |
| auth_sessions | 用户归属、令牌摘要、过期与撤销状态，摘要唯一 |
| projects | 租户归属、项目名称、状态和访问修订号 |
| memberships | 项目成员、角色和状态，每项目每用户唯一，复合外键保证同租户 |
| environments | 每项目一个默认环境、当前配置修订和状态 |
| environment_revisions | 不覆盖的配置历史，保存状态、配置、修改人、原因和时间，环境内修订号唯一 |
| resources | 数据集或知识库、来源版本、连接器与密钥引用、登记状态，环境内名称唯一 |
| grants | 来源、用户或角色、动作、允许或拒绝、约束和有效期，同来源主体动作唯一 |
| audit_events | 操作者、动作、目标、结果、原因和修订，不保存令牌、查询结果或连接信息 |

资源到环境、环境到项目、成员到用户均使用含归属的复合外键。直接写入跨租户成员或跨项目资源会被数据库拒绝。用户授权必须关联本项目已有成员。状态、角色、动作和授权效果有 CHECK 约束。项目成员列表、授权列表、资源列表和审计均有分页与对应索引。

## HTTP 接口

所有路径以 `/v1` 开头，参数中的 p、r、u、g 分别为项目、资源、用户和授权 ID。JSON 输入拒绝额外字段。

| 方法与路径 | 权限与行为 |
| --- | --- |
| POST /auth/login | 账号密码验证，Cookie 会话；统一 401 错误与临时锁定 |
| POST /auth/password | 验证当前密码后修改，吊销所有会话 |
| GET /me | 当前认证主体、显示名与本地用户名 |
| POST /auth/logout | 撤销当前会话 |
| GET /projects | 仅列当前有效成员项目 |
| POST /projects | 租户管理员创建项目 |
| GET /projects/{p}/members | 项目管理员查看成员 |
| PUT /projects/{p}/members/{u} | 项目管理员设置角色与成员状态，不可撤销或降级自己的管理权 |
| GET /projects/{p}/workspace | 成员查看个人可用来源、数据约束、动作及修订号 |
| GET /projects/{p}/environment | 项目管理员查看当前配置 |
| PUT /projects/{p}/environment | 使用 expected_revision 更新配置和状态，冲突返回 409 |
| GET /projects/{p}/environment/revisions | 项目管理员按修订号分页读取历史 |
| GET /projects/{p}/resources | 项目管理员查看已登记资源，包括未启用资源 |
| POST /projects/{p}/resources | 项目管理员登记资源 |
| PUT /projects/{p}/resources/{r} | 使用 expected_source_version 更新来源版本或引用，资源类型不可变 |
| PUT /projects/{p}/resources/{r}/status | 项目管理员启用或禁用来源 |
| GET /projects/{p}/resources/{r}/grants | 项目管理员查看授权 |
| PUT /projects/{p}/resources/{r}/grants | 按来源、主体、动作幂等设置授权 |
| DELETE /projects/{p}/resources/{r}/grants/{g} | 项目管理员撤销授权 |
| POST /projects/{p}/authorize | 对当前用户可发现来源返回单动作决策，不可见来源统一 404 |
| POST /projects/{p}/scope | 解析所选来源的当前数据权限，有任一不可用来源即拒绝整次请求 |
| GET /projects/{p}/audit | auditor 角色查看项目操作记录，项目角色当前单选，admin 不自动拥有审计权 |

列表支持 `after` 和 `limit`，结果为 `items` 与 `next_cursor`。环境历史的游标是修订号，其余为 UUID，审计 UUID 游标用于遍历当前记录，不作为后续事件流的顺序契约。workspace 按用户过滤返回全部可见来源，Agent 版本列表已由 M2 接入，仅列项目启用版本。资源目录不向业务用户返回连接器和密钥引用。

管理端称为“项目运行配置”，后端仍使用 Environment 与 /environment。该对象不自动启动进程或容器；当前 run_seconds、状态与修订已生效，查询限额、存储及模型引用待相应执行器接入。

配置更新的示例请求如下。

```json
{
  "expected_revision": 1,
  "status": "active",
  "config": {
    "limits": {"run_seconds": 300, "query_seconds": 30, "max_rows": 10000, "max_result_bytes": 10485760},
    "storage_ref": "private-default",
    "model_policy_ref": "no-external-model"
  },
  "reason": "设置项目执行限额"
}
```

授权请求每次设置一个动作，例如给指定用户限定华东金额汇总列。subject_id 应替换为实际用户 UUID。

```json
{
  "subject_kind": "user",
  "subject_id": "11111111-1111-4111-8111-111111111111",
  "action": "query",
  "effect": "allow",
  "constraints": {
    "rows": [{"field": "region", "op": "in", "values": ["华东"]}],
    "columns": ["region", "amount"],
    "masked_columns": []
  }
}
```

## 后续模块的接入规则

[Policy](../../data_agent/identity/policy.py) 提供 `authorize(principal, action, ResourceRef)` 和 `resolve_scope(principal, project_id, source_ids)`。调用者使用经过认证的 Principal，在事务中读取当前授权，提交同事务的审计记录。拒绝的操作会回滚业务事务，HTTP 层另行记录拒绝审计。所有数据库提交都在发送 HTTP 响应之前完成，审计无法落库时不发布成功结果。

项目 admin 只获得配置管理权，auditor 只获得审计读取权。analyst 和 member 不自动获得数据权限。可分别给角色或用户授 discover、query、read、export、view_sql。显式拒绝优先。多个命中的 allow 授权采用约束交集，同字段行范围取交集、允许列取交集、脱敏列取并集。空行范围或空列集合不得被执行器解释成无限制。移除一个限制较严的 allow 授权可能扩大范围，管理端需要展示变更后的有效权限。

query 适用于数据集，read 适用于知识库。export 和 view_sql 在单独授权之外还需要当前数据读取权，返回两者合并后的约束及最早有效期限。权限解析只返回约束，后续连接器必须实际执行，不能将一次允许决策当成永久凭证。

Scope 指纹覆盖主体、项目、环境、来源 ID 与版本、有效数据约束和有效期限。所选来源顺序、密钥轮换、环境限额修改和导出授权变更不影响数据指纹。暂停环境、撤销成员、禁用来源、撤销发现或读取权限会立即拒绝解析。配置和授权变更推进项目 access_revision，配置修改还新增不可变 environment_revision。PostgreSQL 中，授权与配置操作通过项目行锁保持一次事务内的读取一致性。M2/M3 应在领取、恢复、工具访问和交付时重新解析，配合每个操作单独授权。

环境 archive 是终态。M1 保存配置状态与修订，M2 再接入任务取消和租约回收。最小审计直接与业务数据库同事务持久化，外部投递和保留清理由后续治理模块实现。

## 验证

```bash
uv run ruff check data_agent tests/data_agent migrations
uv run pytest -q
uv build
```

测试通过真实 Alembic 迁移创建数据库，覆盖两个租户、同名项目和来源、仅华东用户、全国用户、管理员和审计员。用连接器夹具实际过滤行列，并验证并发解析、显式拒绝、到期、撤权、配置冲突、迁移往返、模型与迁移一致性、审计失败回滚及会话签发和撤销。

可将 `DATA_AGENT_TEST_DATABASE_URL` 指向专用测试 PostgreSQL 后运行 `uv run pytest tests/data_agent -q`。每个测试创建独立 schema 并清理，需要该测试数据库的建 schema 权限。[CI](../../.github/workflows/tests.yml) 分别运行 SQLite 和 PostgreSQL 16 测试、静态检查与构建。当前本机没有可用 PostgreSQL 服务，PostgreSQL 已进行离线迁移 SQL 生成验证，实际数据库测试由该 CI 作业执行。

参考接口行为采用 [FastAPI 认证依赖](https://fastapi.tiangolo.com/tutorial/security/first-steps/)、[SQLAlchemy 复合约束](https://docs.sqlalchemy.org/en/20/core/constraints.html)和 [Alembic 迁移](https://alembic.sqlalchemy.org/en/latest/tutorial.html)的正式接口。
