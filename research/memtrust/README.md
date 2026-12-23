# MemTrust：LoCoMo 本地验证

此目录独立于 DataAgent 主工程，与 `third-party/ladrag` 并列。使用
[MemTrust](https://github.com/RudrenduPaul/memtrust) 的 `run_locomo`、
`LLMJudge` 和结果类型，对比 **OpenViking 嵌入式 SDK** 与
**Mem0 OSS 本地 Python 库 + 本地 Qdrant**，不是 Mem0 云服务。
不复制上游源码，不改变主工程的依赖或打包配置。

## 评测口径

**这是 MemTrust 的检索结果评分，不是 LoCoMo 官方的生成式 QA 准确率。**
上游直接把 top-k 记忆文本交给同一个 judge，没有“检索 → 回答生成”的步骤。
因此不能把结果直接与论文或厂商的 QA leaderboard 数值比较。

- 固定 MemTrust commit `5c77f0c9923839b5ee90c4c79c65651e9af242ba`；
  Mem0 固定 `mem0ai==2.0.12`。
- OpenViking 固定 `0.3.24`：此版本仍公开 `OpenViking` 嵌入式客户端；
  新版本已移除该接口，不能直接升级后沿用本实现。
  同时限制 `xxhash<4`：4.x 不再接受该版本索引实现传入的字符串，
  否则初始化看似成功，实际写入向量时会失败。
- 官方 `locomo10.json` 是顶层 sample 列表，包含嵌套 `conversation`。
  上游加载器要求 `{"conversations": [...]}`，本入口负责严格转换，
  不使用上游自带的合成样本。
- 每个原始 session 合并为一份带日期、对话 ID、说话人的 transcript；
  两个后端接收相同文本。OpenViking 每份 transcript 创建原生 session，
  commit 后等待抽取任务和向量索引完成；Mem0 每份 transcript 执行
  `Memory.add(..., infer=True)`。这是 **session 级写入**，不是逐 turn 写入。
- 仅使用对话文本和数据集已有的 `blip_caption`；不请求图片，
  不把 QA、答案、`session_summary`、`event_summary`、`observation` 写入记忆。
- 官方类别映射：1 multi-hop、2 temporal、3 open-domain、4 single-hop、
  5 adversarial。类别 5 的 `adversarial_answer` 是诱导答案，不能作为真值；
  统一以“无法从对话回答”为预期，分别报告包含/排除类别 5 的准确率。
- 每个“后端 × 对话”启动独立子进程并使用新存储目录，避免 OpenViking
  单例、跨对话记忆或上次实验的数据污染；两个后端顺序执行。
- 每次实验必须使用新的输出目录，不提供不可靠的断点重放，不调用 reset
  或删除已有记忆。失败后保留产物，换一个目录重跑。

## 1. 安装

在仓库根目录执行（推荐 Python 3.12，需有 `uv`、Git）：

```bash
uv sync --project third-party/memtrust --frozen --python 3.12 --extra mem0 --extra openviking --extra dev
cd third-party/memtrust
```

后续命令都在此目录执行。单独验证一个后端时可以仅安装对应 extra。
OpenViking 包含原生组件，必须使用其提供对应平台 wheel 的 Python/操作系统。
“本地 SDK”只表示记忆存储在本机；配置中的 LLM、embedding、judge
仍可能调用付费远端模型，LoCoMo 全量运行可能产生大量请求和费用。
示例模型仅用于起步，可换成自己的兼容接口；不要把真实密钥提交到 Git。

## 2. 准备真实数据

```bash
uv run locomo-bench download --output data/locomo10.json
uv run locomo-bench prepare \
  --dataset data/locomo10.json \
  --output data/smoke.json \
  --max-conversations 1 --max-questions 5
```

下载来自 `snap-research/locomo` 固定 revision
`3eb6f2c585f5e1699204e3c3bdf7adc5c28cb376`，
并校验 SHA-256。数据集不随本工程分发；使用须遵守其
[许可](https://github.com/snap-research/locomo/blob/main/LICENSE.txt)。
也可以自行下载，再把**原始官方文件**传给 `--dataset`。
`prepare` 完全离线，不调用任何模型。`run` 内部会执行同样转换，
不需要把 `smoke.json` 再传回去。

## 3. 配置模型

```bash
cp configs/mem0.json.example configs/mem0.json
cp configs/openviking.json.example configs/openviking.json
export OPENAI_API_KEY='填写自己的模型密钥'
export MEMTRUST_JUDGE_API_KEY='填写自己的裁判模型密钥'
export MEMTRUST_JUDGE_MODEL='deepseek-chat'
export MEMTRUST_JUDGE_BASE_URL='https://api.deepseek.com'
```

配置 JSON 支持 `${环境变量名}`，缺少变量会报错，不会默默替换为空。
不自动加载 `.env`。启动时解析并固定配置，通过子进程 stdin 传递，
不将展开后的密钥写入实验配置文件（OpenViking 的临时配置退出时清理）。
需要切换服务时修改两个配置中的模型、API 地址、维度，
并让两边使用同样的抽取模型、embedding 模型和维度，保持可比性。
Mem0 的 `openai_base_url` 与 OpenViking 的 `api_base` 不是同一个字段。
Mem0 必须显式设置 `embedder.config.embedding_dims`，并与 Qdrant 维度一致；
存储路径、collection、history 数据库由入口强制放在当前实验目录。
目前不支持远程向量库或 Mem0 graph memory。

Judge 使用 MemTrust 原生配置及评分提示词。API 地址需符合上游
`/chat/completions` 路径约定（如 OpenAI 使用 `https://api.openai.com/v1`）。
若选用 reasoning 模型，应自行核对它是否接受上游固定发送的
`temperature=0`、`max_tokens=100`，不要把不兼容导致的未评分当成准确率。

## 4. 先小样本，再全量

```bash
uv run locomo-bench run \
  --dataset data/locomo10.json \
  --openviking-config configs/openviking.json \
  --mem0-config configs/mem0.json \
  --output-dir runs/smoke-001 \
  --max-conversations 1 --max-questions 5

uv run locomo-bench run \
  --dataset data/locomo10.json \
  --openviking-config configs/openviking.json \
  --mem0-config configs/mem0.json \
  --output-dir runs/full-001

uv run locomo-bench report runs/full-001/report.json
```

`--max-questions` 是**每段对话**的前 N 道题；始终写入所选对话的全部
session，不因减少题目而删去历史。也可用 `--backends mem0` 或
`--backends openviking` 单独运行，只需对应 `--*-config`。
`--top-k` 默认为 5；OpenViking 只取 L2 memory，读取全文后评分，
不把资源、skills 或目录摘要混入答案。
`--timeout` 默认 600 秒，用于抽取/索引等待和 judge HTTP 请求；
`--worker-timeout` 默认 7200 秒，是单个后端单段对话的总时限。

若有人工核验过的坏题清单，可传 `--exclude 文件`，格式为 JSON 字符串
列表或每行一个 ID。ID 固定为 `sample_id::原始QA索引`（从 0 开始）。
不内置未经验证的排除清单；排除 ID 必须属于本次选中的题目。

## 5. 检查产物

| 产物 | 内容 |
|---|---|
| `manifest.json` | 数据校验和、上游 revision、依赖版本、题目选择、judge、模型设置及配置校验和，不记录密钥 |
| `dataset.json` / `inputs/` | 转换后的完整输入与逐对话输入，可审查有无答案泄漏 |
| `report.json` | 汇总指标、分类型准确率、逐题真值/检索文本/judge 判定和异常 |
| `summary.csv` | 两个后端的完成状态、评分覆盖率、错误数、总体/非对抗准确率 |
| `<backend>/<index>/result.json` | 单段对话结果、逐操作审计记录、judge token 用量及估算费用 |
| `<backend>/<index>/trace.json` | 写入诊断、召回记忆 ID/文本/分数、客户端耗时 |
| `<backend>/<index>/worker.log` | 原生 SDK 日志；任务失败先查看这里 |
| `<backend>/<index>/workspace` 或 `qdrant` | 隔离的本地记忆存储，保留供排查 |

必须同时看 `status=complete` 和 `coverage=1`。MemTrust 的 `accuracy`
只统计已评分且无异常的题；`partial` 不算正确，未评分/异常不会被当成
0 分掩盖。出现未评分、后台抽取失败、索引失败、子进程异常或超时，
入口返回非零退出码并保留诊断，不能只引用剩余题目的高准确率。
空召回单独记录，不代表接口故障；Mem0 零抽取记录在 trace 中。

费用只累计 **judge** 的上游估算，不包含两个记忆后端的抽取/embedding
费用，不能当作实验总成本。耗时是客户端 wall-clock，不是公平的底层
引擎延迟测试。模型随机性、供应商模型更新也会影响复现。
输入、报告和 SDK 日志可能包含对话内容；运行目录和本地配置已加入忽略规则，
应按自己的数据治理要求保存，不要公开密钥或敏感数据。

## 离线开发检查

```bash
uv run --extra dev ruff check src tests
uv run --extra dev pytest -q
```

测试覆盖真实 MemTrust runner、假 SDK / 假 judge、真实 Mem0 + 本地 Qdrant +
本地假模型 HTTP 服务的子进程链路，以及真实 OpenViking 本地存储、
提交任务、索引和查询链路（替换模型抽取与 embedding，不访问真实模型）。
无需真实模型密钥，不下载真实数据，也不声称完成真实模型评测。
