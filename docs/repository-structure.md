# 仓库结构与后续开发

本次整理保留根目录 data_agent 的平铺布局，将论文复现单独放进 research/ladrag。根项目发行包名为 data-agent，研究包名为 ladrag，Python 导入名称分别为 data_agent 和 ladrag。

## 当前结构

```text
data-agent/
├── data_agent/                   # 产品后端
│   ├── api.py                    # FastAPI 应用工厂、依赖、异常处理与路由装配
│   ├── cli.py                    # 管理与 worker 命令入口
│   ├── db.py                     # 引擎、会话和事务基础设施
│   ├── errors.py                 # 通用领域错误
│   ├── models.py                 # 当前 M1/M2 ORM 模型
│   ├── schemas.py                # 当前 M1/M2 请求契约
│   ├── identity/                 # 认证、授权和身份 HTTP 接口
│   ├── environments/             # 项目、成员、环境、资源配置与 HTTP 接口
│   └── runs/                     # 会话、Run、状态机、SSE 和模拟 worker
├── frontend/                    # React / TypeScript 产品前端
├── tests/data_agent/             # 产品测试
├── migrations/                  # 产品数据库迁移
├── alembic.ini                  # 指向当前根目录产品包
├── research/
│   └── ladrag/
│       ├── pyproject.toml         # 独立研究依赖、打包和 CLI
│       ├── README.md
│       ├── src/ladrag/            # 论文复现与策略实现
│       ├── tests/                # 研究测试
│       └── docs/                 # 研究说明与离线处理契约
├── third-party/                 # 外部代码及许可证、来源说明
├── docs/
│   ├── repository-structure.md
│   └── design/                  # 产品架构和模块设计
├── .github/workflows/tests.yml   # 产品与研究分别验证
├── pyproject.toml               # 产品依赖和 uv workspace
└── uv.lock                      # 两个项目共用锁文件
```

采用 [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/)统一锁定依赖，各项目独立声明包、构建产物和入口。共享 workspace 不会自动阻止跨包导入，因此代码边界仍需要在开发和安装验证中检查。

## 已修正的问题

| 原问题 | 调整 |
| --- | --- |
| 产品已迁出 src，但打包、Alembic、CI 仍指向旧目录 | 根 wheel 只打包 data_agent，Alembic 与 CI 使用根目录路径 |
| 产品与论文共同使用 ladrag 发行名和依赖 | 根项目改为 data-agent，研究包独立为 ladrag，NetworkX 和 PDF 依赖归研究包 |
| 自行维护的论文复现位于 third-party | 移至 research/ladrag，保留 third-party 用于外部代码 |
| 论文测试与产品测试一起发现 | 论文测试迁至研究项目，产品默认测试只覆盖产品 |
| api.py 同时包含应用装配和大量业务接口 | 身份及环境接口迁至对应模块 routes.py，保留原 HTTP 路径和应用工厂入口 |
| 根 README 为空，文档仍引用旧路径 | 补齐入口、开发命令、模块边界并更新已有设计文档 |
| 系统和 IDE 元数据被提交 | 移除已跟踪的 .DS_Store、.idea 元数据并增加忽略规则 |

## 模块放置和调用方向

新增产品能力继续放在 data_agent 下。HTTP 参数解析和响应编排放在 routes.py，业务事务放在 service.py，纯状态规则放在 state.py 或具有具体职责的文件。api.py 负责注册路由和共享请求依赖。worker 通过服务层操作状态，避免把 HTTP 请求对象传入业务逻辑。

当前 models.py、schemas.py 继续作为 M1/M2 的稳定入口。它们的规模尚可维护，本次没有移动持久化模型或改动迁移历史。后续新增模块可以在自己的目录定义模型和请求类型，并由统一模型入口导入，保证 Alembic 能看到全部表。不要在不同模块重复创建 Base、数据库引擎或会话工厂。

| 后续模块 | 建议位置 | 主要依赖 |
| --- | --- | --- |
| M3 运行时绑定 | data_agent/runtime/ | 身份策略、会话与 Run、受控工具契约 |
| M4 产物管理 | data_agent/artifacts/ | 当前主体、来源权限、存储和 Run |
| M5 指标查询 | data_agent/queries/ | 授权决策、指标契约、数据源连接器 |
| M6 知识检索 | data_agent/knowledge/ | 来源权限、统一证据契约、检索适配器 |
| M7 结论校验 | data_agent/answers/ | 查询与文档证据、结果引用 |
| M8 治理 | data_agent/governance/ | 审计、预算、清理与运营接口 |
| 后续长期记忆、审批和沙箱 | data_agent/memory/、approvals/、sandbox/ | 平台已有的授权和生命周期管理 |

上述未来目录按实际实现创建。本次没有增加空模块。当前会话与 Run 在 runs 中共同处理，不为每个数据表单独建包。环境模块目前还承担项目、成员管理，后续这些管理能力增长后可以再独立成项目管理模块。

M6 接入时，产品侧定义稳定的检索请求和证据返回类型，在 knowledge/adapters/ 内转换 LAD-RAG 的调用和结果。平台先解析授权来源，再调用适配器。research/ladrag 不导入产品的用户、会话、Run 或数据库模型。生产部署是否安装该策略由当时的产品依赖配置决定，当前尚未默认集成 LAD-RAG。

研究项目中的新策略、评测和实验脚本放在 research/ladrag 内，其他研究项目可按需要成为 workspace 新成员。外部源码、上游修改及许可证放在 third-party。实验数据、凭证、数据库、缓存和构建产物不加入源码版本控制。

## 开发和验证

在仓库根目录开发产品。

```bash
uv sync --frozen --extra dev
uv run --extra dev pytest -q
uv run --extra dev ruff check data_agent tests/data_agent migrations
uv run alembic upgrade head
uv build
```

单独验证研究项目。

```bash
uv run --package ladrag --extra dev --extra pdf pytest -c research/ladrag/pyproject.toml research/ladrag/tests -q
uv build --package ladrag
```

uv sync 精确同步所选项目。切换研究与产品后重新执行所需项目的同步命令，或在命令中显式带上 --package 与 --extra。需要同时开发时可执行以下命令。

```bash
uv sync --frozen --all-packages --all-extras
```

同时安装便于实验联调，仍应保留两个项目的独立安装和测试。构建后产品 wheel 的名称以 data_agent 开头，研究 wheel 以 ladrag 开头，旧 dist 里的同名历史构建不代表当前配置。

前端工程已落在 [frontend/](../frontend/README.md)，构建与依赖由独立 package.json 和 package-lock.json 管理。浏览器访问统一 /v1 API，不导入 Python 研究代码。
