# LAD-RAG 离线数据处理逻辑

本文档定义从原始 PDF 到可供在线 Agent 使用的文档图与索引的离线处理契约。目标是让每个中间结果可复查、可恢复，并避免后页信息泄漏到前页。

## 输入与输出

输入是一份 PDF 和稳定的 `document_id`。输出根目录为：

```text
artifacts/<document_id>/
├── manifest.json
├── document_graph.json
├── working_memory.json
└── pages/
    ├── page_0001.png
    ├── page_0001.elements.json
    ├── page_0001.relations.json
    ├── page_0001.memory.json
    └── ...
```

- `manifest.json`：源文件绝对路径、SHA-256、页数、渲染 DPI、节点与边数、schema 版本；用于确认缓存是否属于当前 PDF。
- `*.png`：渲染给 LVLM 的页面图像。默认 300 DPI，与论文设置对齐。
- `*.elements.json`：页面对象的原始结构化结果。每个对象包含 `object_id`、类型、原始内容、自包含摘要、位置、视觉属性和元数据。
- `*.relations.json`：本页新增的跨页或结构关系，每条边都带来源、置信度与生成方式。
- `*.memory.json`：处理完该页后的工作记忆快照。
- `document_graph.json`：最终的节点、边和属性，供符号检索加载。

## 必须遵循的处理顺序

对每页 `p = 1..N` 串行执行：

1. 将页渲染为 PNG；页面图像一旦写入便复用，保证同一模型输入可重现。
2. 用 LVLM 或 fallback 解析该页，生成自包含元素。对象 ID 必须满足 `<document_id>/page_<p>-obj_<nnn>`。
3. 读取 `p-1` 页后的工作记忆，用当前对象推断关系。此时只能访问历史页和当前页，不能读取未来页。
4. 依据当前标题、实体、话题和待解释图表更新工作记忆。
5. 原子写入当前页的元素、关系和记忆快照。

页面完成后才允许处理下一页。全部页面完成后统一构建 NetworkX 图，并以每个节点的 `summary` 建立神经索引。

## 工作记忆字段

| 字段 | 用途 |
| --- | --- |
| `section_queue` | 当前章节路径；页面对象可连接到最深层章节节点。 |
| `active_entities` | 在连续页面中持续出现的实体及其对象 ID。 |
| `semantic_topics` | 持续主题，用于判定跨页延续。 |
| `unresolved_objects` | 已出现但尚待正文解释的图、表或占位对象。 |

默认实现提供确定性更新器，确保无模型环境也可跑通；论文级复现时应以 LVLM 的结构化 JSON 输出替换它，并完整保存模型名、prompt hash 与原始响应。

## 关系规则

离线阶段至少应生成以下关系：

- `reading_order`：同页对象的阅读顺序；
- `is_part_of_section`：对象归属章节；
- `continues`：跨页内容延续；
- `references`：文本引用图、表、脚注或章节；
- `explains`：段落解释视觉对象；
- `summarizes`、`updates`：内容层面的归纳或更新。

每条关系都应只引用已存在对象；图构建时跳过悬空边并在质量检查中报告。

## 缓存、恢复与质量检查

同一页同时存在元素、关系和记忆快照时，`OfflineIngestor` 默认跳过该页，因此长文档失败后可从下一个未完成页继续。要重跑使用 `OfflineIngestionConfig(overwrite=True)`。

开始在线检索前，应检查：PDF SHA-256 是否匹配 manifest、每页对象 ID 是否唯一、对象页码是否一致、每条边两端是否存在、图节点数是否等于所有元素数。当前实现已执行对象 ID 和页码校验，并写出完整图供下游审计。
