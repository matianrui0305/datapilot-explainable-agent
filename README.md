# DataPilot｜多模态数据驱动的可解释问数问答智能体

**让业务问题得到有数据、有依据、可核对的答案。**

DataPilot 面向需要查询业务数据和核对统计口径的使用者，在同一界面完成自然语言问数、文档检索、跨源问答与结果可视化。回答同时展示 SQL、字段匹配、文档片段及数据来源，让用户能够检查数字从哪里来、条件是否进入查询、结论有哪些适用范围。

项目对应第三届“中国电子杯”高校 ICT 产教融合创新大赛赛题八，当前源码基线为 **V1.0.2**。采用 Vue 与 FastAPI，结合受控 NL2SQL、可选 DeepSeek 规划、Schema 召回、关系校验和 RAG 构建可解释查询流程。

![DataPilot运行界面](docs/screenshots/02-query.png)

## 使用场景

业务使用者常常需要同时打开报表、数据库工具与说明文档，才能回答“哪个国家销售额最高”“退款如何计算”“这个数字依据什么”。DataPilot 将这些操作组织到一个提问入口中：数据问题查询数据库，口径问题检索文档，复合问题组合查询结果与原文依据。

## 核心功能

| 能力 | 实现方式 |
| --- | --- |
| 自然语言问数 | 将受控意图转为参数化 SQL，支持计数、筛选、排名、时间序列及多表聚合 |
| 开放式查询规划 | 可选 DeepSeek 输出结构化查询计划，在候选 Schema 内生成查询 |
| Schema Linking | 分层召回表和字段，通过声明关系补齐连接路径，展示字段匹配 |
| 文档问答 | 文档分块、BM25与稀疏召回，支持可选BGE中文向量重排及引用定位 |
| 多模态资料导入 | 接入文本、PDF和图片，支持OCR、页码、文本框位置与质量提示 |
| 自带数据导入 | CSV、JSON、XLSX写入独立SQLite数据源，保留来源哈希 |
| 跨源与公式计算 | 组合结构化结果与业务说明，展示受控公式的计算过程 |
| 多轮与主动澄清 | 复用有限上下文，保存挂起任务，引导补充缺失条件 |
| 图表展示 | 按结果形态选择条形图、折线图、环图和桑基图 |

## 设计亮点

**约束闭环证据链。** 将问题中的指标、时间、地区、对象和排序要求转成显式要素，再经过Schema、计划、语义与SQL检查。不能可靠满足条件时，返回澄清或能力边界提示。

**模型规划与程序执行分离。** 模型生成候选计划，程序检查只读语句、参数、候选字段与外键连接；执行前运行SQLite EXPLAIN。执行失败时最多进行一次受控重写，并重新经过校验。

**数值、口径与展示共用证据。** 图表基于查询结果生成，跨源回答附带文档原文与出处，用户可展开SQL与证据核对。离线规则路径和可选模型路径共同支撑演示与扩展。

## 技术架构

```mermaid
flowchart LR
 U[业务用户] --> V[Vue 前端]
 V --> A[FastAPI API]
 A --> R[意图路由与澄清]
 R --> N[规则 NL2SQL]
 R --> L[可选 DeepSeek 规划]
 L --> S[Schema 召回及关系补全]
 N --> G[SQL 与语义校验]
 S --> G
 G --> D[(SQLite / Chinook)]
 R --> K[BM25 与稀疏检索]
 K --> B[可选 BGE 重排]
 K --> F[文档与 OCR 片段]
 D --> E[答案 SQL 引用 图表]
 B --> E
 E --> V
```

## 业务流程

```mermaid
flowchart TD
 Q[输入问题] --> C{信息是否充分}
 C -->|否| P[澄清并保存挂起任务]
 P --> Q
 C -->|是| R{查询或检索}
 R -->|问数| S[召回表字段并生成 SQL]
 S --> G[校验只读 参数 外键关联与语义]
 G --> X[EXPLAIN 与执行]
 X -->|失败且允许重试| T[最多一次受控修复并重新校验]
 T --> G
 X -->|成功| O[返回数值 SQL 来源与图表]
 R -->|问文档| F[检索片段并返回引用]
 F --> O
```

## 快速启动

使用 **Python 3.12**。前端预构建文件已提供，直接演示无需Node.js；修改前端时使用Node.js 20以上。

在项目根目录准备环境：

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
```

终端一，启动API：

```powershell
cd backend
../.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8020
```

终端二，在项目根目录启动界面：

```powershell
.venv/Scripts/python serve.py 5175 frontend/dist 127.0.0.1:8020
```

打开 `http://127.0.0.1:5175`，API文档为 `http://127.0.0.1:8020/docs`。也可使用根目录的一键启动脚本。默认采用SQLite示例库并关闭DeepSeek；启用模型时，在本地 `backend/.env` 填写自己的接口与模型配置。可选向量依赖见 `backend/requirements-optional.txt`。

## 建议体验流程

1. 提问“客户数量是多少？”，查看查询结果与SQL。
2. 提问“各国家销售额占比”，查看环图及国家销售额。
3. 提问“各国家各音乐类型的销售额分布”，查看桑基图与多表连接。
4. 提问“退款如何处理？”，查看业务文档片段与出处。
5. 上传自己的说明文档，限定检索范围后继续提问。

Chinook为数字媒体商店示例数据；经营数据与业务口径样例用于功能演示。不同来源的统计含义应分别理解。

## 验证与能力边界

```powershell
cd backend
../.venv/Scripts/python -m pytest tests -q
cd ../frontend
npm ci
npm test
npm run build
```

公开仓库保留本地业务文档和Chinook，OHR-Bench原文样本单独按上游要求获取，相关测试在样本缺失时明确跳过。[验证记录](docs/VALIDATION.md)区分实际运行、离线测试与可选模型能力。

当前版本适合受控问数和研究演示。复杂图表的数值绑定、任意问句的稳定查询及生产并发尚未完成全面验证。主查询链路采用应用层SQL校验；导入数据源额外启用SQLite `query_only`与authorizer。部分字段解释仍沿用经营样例口径，核对时以当前数据源、实际SQL与结果为准。

## 目录与资料

```text
backend/app/       API、问数、检索、OCR、语义校验与图表
backend/tests/     后端测试
backend/data/      Chinook、Schema与本地业务样例
frontend/src/      Vue界面与交互
frontend/dist/     预构建界面
docs/             架构、验证记录与截图
knowledge/        可复用知识样例
```

保留 `CHANGELOG.md`、`ARCHITECTURE.md` 和已有开发说明。Chinook许可证见 `backend/data/Chinook_LICENSE.md`；可选第三方数据与模型的获取说明见 [第三方资源](docs/THIRD_PARTY.md)。
