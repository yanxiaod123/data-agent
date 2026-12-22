# LAD-RAG 论文复现与检索策略验证

本包保留 LAD-RAG 的布局感知摄取、文档图和动态检索基线，用于复现方法、替换策略和验证检索效果。当前实现包含确定性提取与检索路径，可逐步替换为模型驱动实现。它是仓库内自行维护的研究代码。

| 路径 | 职责 |
| --- | --- |
| src/ladrag/extractors.py | 页面元素提取边界及 PDF 提取实现 |
| src/ladrag/offline.py | 可恢复的离线摄取与中间结果 |
| src/ladrag/graph.py、relations.py | 文档图和关系构建 |
| src/ladrag/memory.py | 文档解析时的工作记忆 |
| src/ladrag/index.py、retrieval.py | 索引和检索策略 |
| src/ladrag/pipeline.py | 摄取与检索调用入口 |
| tests/ | 研究基线测试，独立于平台测试 |
| docs/ | 研究方法和离线产物说明 |

在仓库根目录执行以下命令。

```bash
uv run --package ladrag --extra dev --extra pdf pytest -c research/ladrag/pyproject.toml research/ladrag/tests -q
uv run --package ladrag --extra pdf ladrag document.pdf "问题" --artifact-root artifacts
uv build --package ladrag
```

[离线数据处理说明](docs/offline_data_pipeline.md)定义页面元素、关系、工作记忆、恢复与产物格式。这里的工作记忆用于文档解析，不承载平台用户记忆。

后续增加实验时，将研究测试、评测脚本和方法说明放在本项目内，数据与产物使用已忽略的 data/、artifacts/ 等目录。产品身份和授权逻辑继续由平台承担，研究算法不依赖 data_agent。产品接入研究结果时，通过产品侧检索适配器完成授权范围转换和结果格式转换。
