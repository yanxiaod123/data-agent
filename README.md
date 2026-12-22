# LAD-RAG reproduction baseline

## DataAgent 产品设计

M1 用户身份与运行环境、[M2 会话与 Run 管理](docs/design/m2-development.md)已实现，启动和接口说明见 [M1 开发文档](docs/design/m1-development.md)。后续模块先读[产品与架构设计](docs/design/README.md)，再按[用户运行环境](docs/design/runtime.md)和[开发契约与验收计划](docs/design/delivery.md)分模块实现。下文介绍仓库现有的离线文档检索基线。

## Research baseline

This repository reproduces the method in *LAD-RAG: Layout-aware Dynamic RAG
for Visually-Rich Document Understanding* (Sourati et al., ACL 2026). It is an
independent implementation: as of 2026-11-19, the paper/project page does not
link an official source repository.

## What is implemented

The implementation follows the paper's two phases:

1. **Layout-aware ingestion** - extract localized page elements, preserve their
   layout metadata, build a NetworkX symbolic document graph, and index each
   element's standalone summary.
2. **Dynamic inference** - run semantic search, optional structural filtering,
   then graph-community contextualization to collect complete cross-page
   evidence. The deterministic policy is deliberately small and testable; its
   interfaces are ready for the paper's GPT-4o/LVLM extraction and agent loop.

```
PDF -> page-element extractor -> document graph + node-summary index
question -> semantic search / graph filter / contextualize -> evidence nodes
```

## Repository layout

| Path | Responsibility |
| --- | --- |
| `src/ladrag/extractors.py` | PDF/LVLM element extraction boundary |
| `src/ladrag/graph.py` | layout, section, reading-order and cross-page graph |
| `src/ladrag/index.py` | local TF-IDF baseline; replace with dense embeddings |
| `src/ladrag/retrieval.py` | dynamic three-tool retrieval policy |
| `src/ladrag/pipeline.py` | ingestion and retrieval facade |
| `tests/` | deterministic graph/retrieval tests |
| `third-party/` | vendored external dependencies only |

## Quick start

```bash
python -m pip install -e '.[pdf,dev]'
pytest
ladrag path/to/document.pdf "Which figures compare revenue by year?"
```

## 离线数据处理

推荐通过可恢复的离线摄取流程生成检索产物：

```bash
ladrag path/to/document.pdf "测试问题" --artifact-root artifacts
```

每份文档会写入 `artifacts/<document_id>/`：300 DPI 的 `pages/*.png`、`pages/*.elements.json`（原始节点）、
`pages/*.relations.json`（关系）、`pages/*.memory.json`（每页后的工作记忆）、
`document_graph.json`、`working_memory.json` 与包含源 PDF SHA-256 的 `manifest.json`。
已有页面产物默认复用，适合长文档中断后继续；传入新的 `OfflineIngestionConfig(overwrite=True)` 可强制重建。

离线阶段的顺序必须是：按页提取自包含元素 → 基于前序工作记忆推断跨页关系 → 更新工作记忆 → 原子写入该页产物 → 汇总建图与建索引。这样每条边都能追溯到具体页面，且不会把后页信息泄漏给前页。

完整的字段定义、缓存恢复策略和质量检查见 [离线数据处理说明](docs/offline_data_pipeline.md)。

## Paper-faithful extension plan

The paper uses GPT-4o for page-level visual extraction, working-memory updates,
cross-page relation generation, and an iterative agent (temperature 0, up to 20
rounds). Replace `PyMuPDFTextExtractor` with an LVLM-backed `PageExtractor`,
add the running-memory and relation prompts, and replace `DynamicRetriever`'s
deterministic policy with a tool-calling LLM. Keep the three tool contracts
unchanged: semantic search, graph filter, and community contextualization.

The paper evaluates Perfect Recall, Irrelevant Pages Ratio, and downstream QA
on MMLongBench-Doc, LongDocURL, DUDE, and MP-DocVQA; evaluation adapters are
the next implementation module.
