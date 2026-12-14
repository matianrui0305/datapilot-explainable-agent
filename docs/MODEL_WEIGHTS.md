# 模型权重与外部数据说明

## 1. 本地稠密嵌入模型（可选，未随包提交）

| 项目 | 说明 |
|---|---|
| 模型 | `BAAI/bge-small-zh-v1.5`（512 维中文嵌入） |
| 体积 | 约 92 MB |
| 默认状态 | `DENSE_EMBEDDING_ENABLED=false`，不加载 |
| 获取方式 | `cd backend` 后执行 `.venv\Scripts\python.exe download_models.py`（可用 `HF_ENDPOINT=https://hf-mirror.com`） |
| 回退策略 | 未下载或加载失败时，自动回退到字符 n-gram 稀疏检索，功能不受影响，仅语义重排质量下降 |

权重目录固定为 `backend/data/models/`，不进入源码包，避免 ZIP 体积过大及许可证重复分发。

## 2. OCR 模型

- 使用 `rapidocr-onnxruntime==1.4.4`，模型随 Python 包分发，无需额外下载。
- 首次识别时加载到内存需要数秒，之后常驻。

## 3. 数据库

- `backend/data/chinook-official.db` **不随包提交**。首次启动时由 `backend/data/Chinook_Sqlite.sql`（官方 Chinook 1.4.5，595 KB）自动生成，并做 `integrity_check` 与 `foreign_key_check`。
- 用户上传的数据集、会话和术语文件写入 `backend/data/user/`，不进入交付包。

## 4. 文档知识库

- `backend/data/documents/`：6 份本地多格式业务文档（JSON / Markdown / CSV / HTML）。
- `backend/data/ohr_bench/sample.json`：OHR-Bench V2 固定上游版本的 8 条页级样本；打包时同时导出为 `knowledge/ohr-01..08-*.txt`。
- 合计 14 份知识样本，覆盖 csv / html / json / md / txt 五种格式，满足赛题「不少于 10 份多格式知识样本」的要求。

## 5. 在线模型

- DeepSeek 为可选能力，默认 `DEEPSEEK_ENABLED=false`，未配置 API Key 时全部走确定性规则与本地检索。
- 启用方式见 `backend/.env.example`；密钥只写入本机 `backend/.env`，该文件被 `.gitignore` 与打包脚本双重排除。
