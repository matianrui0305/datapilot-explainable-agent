# 更新记录

## V1.0.2 — 2026-10-19（提交定稿）

- 交付文档升级为 V1.0.2：设计报告 26 页、技术实现说明书 25 页，统一「难题 2 / 3 / 5 / 9 四项重点 + 其余五项支撑」口径。
- 源码包补齐知识库索引：`knowledge/` 汇总 14 份样本、5 种格式，附 `README.md` 说明来源与用途。
- `README.md` 增加完整目录结构；移除内部进度、人员分工与历史交付包说明。
- 交付包内 `backend/.env` 保留演示用 API 配置，稠密向量默认关闭。

## V1.0.1 — 2026-10-19（初赛交付版）

在 V1.0.0 基线上合并 2026-10-18 的同步包（28 个文件，+2185 / −250），并保留全部可视化能力。

### 本次合并的改动

- **后端缺陷修复 8 项**：同名艺术家/专辑/曲目的约束绑定、子串误匹配、大小写不一致、会话文件整份重写、开放式问数无总预算、检索无相关性下限、跨源失败抛技术术语。
- **新增 3 类问法**：自然语序排名（「销售额最高的国家是哪个」）、基础实体计数（专辑/发票/曲目/员工/艺术家/播放列表/音乐类型）、价格极值。
- **前端改版**：暖色玻璃主题（磨砂面板、大圆角、橙色光晕）、表定位改 HTML 卡片、三栏可拖拽、技术详情块可拉伸、首屏引导卡。
- **新增工具**：`configure-deepseek.ps1/.bat`、`benchmarks/` 三支脚本、`demo/` 录像前自检与准备脚本。

### 合并时保留/修复的本机能力

- 保留 `backend/app/charting.py` 与四类图表（桑基 / 折线 / 环图 / 条形），并把三个新组件改用主题 CSS 变量配色。
- 保留两期增长率（`growth_rate`）与二维流向（`country_genre_flow` / `year_genre_flow`）。
- 恢复「各音乐类型销售额排名」返回全部 24 类（合并后又被 `limit=1` 截断）。
- 恢复「平均每张订单有多少首曲目」在订单计数之前的判定顺序。
- 新增能力边界：预测/外推类问题明确拒答并给出替代问法，不再掉进文档检索。

### 交付与启动

- `一键启动DataPilot.bat` 重写为纯 ASCII：首次自动建 venv、装依赖，之后直接启动 8020 / 5175。
- 前端 `dist` 随包提供，评委机器不需要 Node.js。
- `requirements.txt` 拆分：核心依赖 10 项；`sentence-transformers` 移入 `requirements-optional.txt`（避免首次安装拉取约 2 GB 的 PyTorch）。
- 交付包：`DataPilot-V1.0-submission-2026-10-19.zip`（含预构建前端、Schema、14 份多格式知识样本、`.env`、MANIFEST 与 SHA-256）。

### 回归

- 后端 pytest：**369 passed / 0 failed**。
- 前端 `node build.mjs`：24 modules，dist 141.88 kB / gzip 51.19 kB。
- 干净目录验收：解压 → `setup.ps1` 建 venv 装依赖 → 启动 → `/health` OK → 问数返回 237 条流向 → 文档问答命中 `refund_policy.md`。

## V1.0.0 — 2026-10-18（校内初赛提交版）

本版是初赛提交基线，版本号在 `VERSION`、`README.md`、`backend/app/main.py`、`backend/app/capabilities.py`、`backend/app/schema_catalog.py` 与源码包名中统一为 **1.0.0 / V1.0**。

### 合并 v5 交接内容

- 意图识别扩充与 `intent_patterns` 调整，减少规则未命中导致的误澄清。
- 新增显式条件约束 `query_constraints`：问句中的年份、国家/区域、指标、排名等条件必须进入 SQL 参数，执行前由语义校验器核对。
- 修复重复文本被误判为歧义而触发澄清的问题（`textnorm.collapse_repetition`）。
- 修复单列聚合结果（如客户数量为 0）在回答模板中渲染异常的问题。
- 修复挂起任务/会话过期后仍被复用的交互问题。

### 扫描件表格修复

- `backend/app/ocr.py`：OCR 文本区域改为按 `center_y` 行聚类（容差取文本框高度中位数的 0.6 倍，且不小于 4px），行内按 `x` 排序，异常时回退原始顺序。
- `backend/app/rag.py`：证据视图区分【表格结构】与【OCR 原始文本】，并标注列序可信度。
- `backend/app/deepseek_client.py`：提示词冲突时以表格结构为准。
- 新增 `backend/tests/test_ocr_table_order.py` 覆盖 7 种问法的行列顺序回归。

### 新增启动与打包能力

- `start-datapilot.ps1` + `启动DataPilot.bat`：固定端口静态启动（后端 8020 / 前端 5175）。
- `serve.py`：静态服务内置 `/api`、`/health` 反向代理，并设置 index.html `no-store` 缓存策略。
- `setup.ps1` 增加前端构建，安装完成后可直接用静态启动脚本。
- `package_submission.py` 打包时自动校验赛题源码要求（Schema、≥10 份多格式样本、依赖版本、环境示例、README、启动脚本、版本一致性、无密钥/数据库/缓存）。

### 赛题覆盖测试修复（2026-10-18 晚）

- `nl2sql.py`：把“平均每张订单有多少首曲目”交给专用 `avg_tracks_per_invoice` 计划，修复被订单计数分支抢先的问题（B2-15）。
- 新增两期增长率能力：`intent_patterns.parse_growth_rate` + `growth_rate` 计划 + `execute` 计算；语义校验与计划覆盖率支持 `base_year/current_year` 双期间参数（M3-03）。
- `document_quality.py`：新增繁体字识别与繁简建议、常见业务错别字建议、低 DPI/低像素插图告警（M9-06/07/08）。
- 赛题覆盖矩阵复测：**95/95** 通过（基础 35/35、中级 60/60）。
- 新增 7 条回归测试；后端 pytest **362 通过 / 0 失败**。

### 答案区可视化（2026-10-18 晚）

- 新增 `backend/app/charting.py`：按结果形态输出图表规格（JSON），不绘制、不改数。
  - 二维流向 → 桑基图（来源 → 去向 → 数值；过多来源/去向折叠为「其他（N 项）」，小于总流量 1% 的流带不显示并注明）。
  - 时间序列 → 折线图（横轴必须是年份/年月，分类轴仍走条形图）。
  - 占比/构成 → 环图（前 8 项单列，其余合并为「其他」）。
  - 排行榜 → 条形图（前端原有组件）。
- 新增两个二维流向意图：`country_genre_flow`（各国家各音乐类型的指标分布）、`year_genre_flow`（各年份各音乐类型）。
- 前端新增零依赖 SVG 组件：`SankeyChart.vue`（流带贝塞尔、标签避让、悬停高亮）、`LineChart.vue`（自适应刻度）、`DonutChart.vue`（图例+占比）。
- `App.vue` 结果区按 `explanation.chart.type` 分流渲染；无图表规格时保持原条形图行为。
- 修复「各音乐类型销售额排名」被 `LIMIT 1` 截成单条的问题；「占比/比例/分布」问法不再落到文档检索。
- 新增 `backend/tests/test_charting.py`（7 条），后端 pytest **369 通过 / 0 失败**。

### 验收结果（详见 `outputs/` 与 `docs/`）

- 固定评测：NL2SQL 12/12，RAG 10/10，交互 5/5。
- 后端 pytest：源码包解压后 355 通过 / 1 跳过 / 0 失败（跳过项需要组委会赛题 PDF，该文件不随包分发）；开发机全量 369 通过。
- 扫描件表格端到端：7 种问法全部行列正确。
