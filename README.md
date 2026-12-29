# DataAgent

企业分析 Agent 平台。当前已完成 M1 用户身份与运行环境、M2 会话与 Run 管理，执行端使用模拟 worker。后续将接入真实 Agent、受治理的数据查询和检索能力。

## 代码入口

| 内容 | 位置 | 用途 |
| --- | --- | --- |
| 产品后端 | [data_agent/](data_agent/) | 身份、环境、会话、运行治理和后续产品模块 |
| 产品测试 | [tests/data_agent/](tests/data_agent/) | 平台接口、权限隔离、事务和状态机测试 |
| 数据库迁移 | [migrations/](migrations/) | 产品数据库的增量迁移 |
| 论文复现与策略验证 | [research/ladrag/](research/ladrag/) | 独立研究包，保存算法、实验测试和离线处理说明 |
| 外部源码 | [third-party/](third-party/) | 需要随仓库保存的第三方代码及来源说明 |
| 设计与开发说明 | [docs/](docs/) | 产品设计、模块接入和仓库结构约定 |

完整目录和后续模块放置方式见[仓库结构说明](docs/repository-structure.md)。

## 本地完整体验

运行 `uv run python scripts/start_demo.py` 可一键启动后台体验环境。后端、模拟 worker、体验项目与分权限账号的准备和启动见 [本地体验说明](docs/local-demo.md)。本地账号与初始密码保存在被忽略的 data/demo/accounts.md。前端采用账号密码登录，刷新可恢复会话；身份、导航及模拟版本的含义见[身份与权限说明](docs/design/identity-and-permissions.md)。

## 前端开发

已建立 [React / TypeScript 前端工程](frontend/README.md)，对接 M1/M2 真实接口。开发命令为 `cd frontend && npm ci && npm run dev`，后端与 worker 启动方式见工程说明。

## 前端原型

[可点击产品原型](docs/prototype/index.html) · [原型图总览](docs/prototype/gallery.html) · [前端交接说明](docs/prototype/frontend-handoff.md)

## 产品开发

使用 Python 3.10 及以上版本，在仓库根目录执行。默认使用本地 SQLite，切换 PostgreSQL 可设置 DATA_AGENT_DATABASE_URL。

```bash
uv sync --frozen --extra dev
uv run alembic upgrade head
uv run data-agent bootstrap --tenant 示例企业 --subject owner-subject --name 管理员
uv run uvicorn data_agent.api:create_app --factory --host 127.0.0.1 --port 8000
```

身份初始化及接口联调见 [M1 开发说明](docs/design/m1-development.md)。会话、Run 和 worker 启动见 [M2 开发说明](docs/design/m2-development.md)。

```bash
uv run --extra dev pytest -q
uv run --extra dev ruff check data_agent tests/data_agent migrations
uv build
```

## 检索策略研究

LAD-RAG 拥有独立的包配置、依赖、CLI 和测试。产品安装不会自动安装该研究包。实验命令通过 workspace 选择研究项目。

```bash
uv run --package ladrag --extra dev --extra pdf pytest -c research/ladrag/pyproject.toml research/ladrag/tests -q
uv run --package ladrag --extra pdf ladrag document.pdf "需要验证的问题" --artifact-root artifacts
uv build --package ladrag
```

研究说明见 [LAD-RAG README](research/ladrag/README.md)。产品和研究包使用同一 uv.lock 分别声明依赖，支持独立安装和构建。未来产品通过检索适配器接入实验策略。
