# 第三方验证与参考实现

此目录存放独立于 DataAgent 业务代码的参考实现、模型适配器和评测工具。

| 目录 | 用途 |
|---|---|
| `ladrag/` | 现有 LAD-RAG 参考实现；不是作者提供的官方代码 |
| [`memtrust/`](memtrust/README.md) | 使用 MemTrust 在真实 LoCoMo 数据集验证本地 OpenViking 和 Mem0，含独立依赖、数据转换、隔离运行与审计报告 |

MemTrust 验证环境在其子目录中单独安装，不加入主工程运行时依赖。
