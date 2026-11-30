# 数据目录说明（第一版）

由 `python scripts/generate_samples.py` 生成（随机种子 42，可重复生成）。

## 一、目录结构

```
data/
├── raw/
│   └── pdf/                        原始文档，只读，不做任何改写
│       ├── nursing/      5 份
│       ├── institution/ 10 份
│       ├── emergency/    5 份
│       ├── policy/      10 份
│       └── health/       5 份
├── processed/                      解析、清洗后的中间结果
│   ├── nursing/
│   │   ├── <stem>.md               清洗后的正文（标题独立成行）
│   │   ├── <stem>.pages.json       按页文本 [{page_no, text}]，供 Chunk 记录来源页码
│   │   ├── <stem>.meta.json        解析元信息（doc_id、解析器、页数、字数）
│   │   └── _mineru/<stem>/         MinerU 原始输出（md / content_list.json / images）
│   ├── institution/ emergency/ policy/ health/
├── chunks/                         Parent/Child 切分结果（入库的输入）
│   ├── <分类>/<stem>.chunks.json   parents + children（含元数据、页码）
│   └── summary.json                切分统计
└── manifest.json                   文档元数据清单（入库脚本读取）
```

动态业务数据仍在 `samples/business/*.csv`（CSV 列名与业务表一致，第二阶段建表后导入）。

## 二、文件命名规范

`<类型>_<序号>_<文档名>_<版本>.pdf`

```
nursing_001_养老护理员培训教材·老年人生活照料_v1.pdf
institution_002_护理交接班制度_v1.pdf
emergency_001_老年人跌倒应急预案_v1.pdf
policy_002_养老机构服务安全基本规范（节选）_GB-38600-2019.pdf
health_001_老年高血压健康管理要点_v1.pdf
```

- 版本标签规则：`1.0 → v1`；标准号 `GB 38600-2019 → GB-38600-2019`；法规 `2018修正 → 2018修正`。
- 文件名中的文档名与版本与 `manifest.json`、PostgreSQL `knowledge_documents` 表保持一致，
  便于「看到文件就知道是哪份文档的哪个版本」，也便于版本升级时识别新旧版本。

## 三、PDF 解析（MinerU）

```
pip install "magic-pdf[full]"          # 含 torch / doclayout_yolo / pytorch OCR
python scripts/download_mineru_models.py   # 下载模型到 models/（约 790MB）
python scripts/parse_documents.py          # 解析 + 清洗 -> data/processed/
```

- 解析器：`app/ingestion/parser.py`，MinerU 走 CLI（`-m auto`），
  MinerU 不可用时自动降级 pypdf（配置 `DOC_PARSER`）。
- 配置：MinerU 1.x 必须提供配置文件，项目模板在 `config/mineru.json`，
  运行时补上 `models-dir` / `layoutreader-model-dir` 后生成 `config/mineru.local.json`。
- 页码：优先从 MinerU 的 `content_list.json` 按 `page_idx` 还原，写入 `<stem>.pages.json`。
- 重跑清洗不重跑模型：`python scripts/parse_documents.py --from-cache`（秒级，CPU 单份约 25 秒）。

### PDF 特性

由 `scripts/pdf_writer.py`（reportlab）生成，嵌入微软雅黑 TrueType 字体，
**带可抽取文本层而非扫描图片**。

> 排版换行会在抽取文本中产生硬换行（如「观察\n有无肢体畸形」），
> 需在文档清洗阶段合并换行（中文行尾无标点时合并），否则会切出语义不完整的 Chunk。

## 四、文档内部结构

统一为「标题 + 元信息块 + 章节/条款小标题 + 正文」：

- 护理、健康类按 `第一节 / 一、` 章节组织，验证标题层级切分。
- 政策法规类按 `第三条 / 4.1` 条款组织，验证按条款切分（不同条款不合并）。
- 应急预案类按 `一、识别 → 二、处置 → 三、报告 → 四、后续` 流程组织。

## 五、切分（Parent / Child）

```
pip install -U langchain langchain-text-splitters langchain-core
python scripts/split_documents.py                      # 全量切分 -> data/chunks/
python scripts/inspect_chunks.py --random 30           # 人工抽检 Child
python scripts/inspect_chunks.py --doc-id DOC_POLI_001 -n 5
```

两级切分：`MarkdownHeaderTextSplitter` 认层级，`RecursiveCharacterTextSplitter` 控长度。

| 环节     | 做法                                                                 |
| -------- | -------------------------------------------------------------------- |
| 标题归一化 | MinerU 输出的中文标题不带 `#`，先把 `第一节 / 一、 / 第三条` 转成 `##`、`###` |
| Parent     | 相邻章节打包到 1000~1500 字，保留完整上下文                          |
| Child      | 优先整节（整条款、整个应急阶段）保留，超过上限才递归切（overlap 60）  |
| 页码       | 由 `pages.json` 定位，不靠 Chunk 顺序推断                             |

- 子块目标长度按类型区分：nursing 500 / institution 450 / emergency 450 / policy 600 / health 500。
- 政策类**不与其他条款合并**，避免「第几条怎么规定的」检索串味；也**不跨条款做 overlap**。
- Child 都带 `【上下文】文档名 > 章节` 前缀，并继承 org_id / knowledge_type /
  applicable_role / permission_level / version / effective_status，供检索时过滤。
- 碎片过多时可加 `--merge-sections`（或配置 `CHUNK_MERGE_SECTIONS=true`）合并同 Parent 内相邻小节，
  政策类仍然保持一条一块。

第一版实测（35 份样例文档，每份 1 页）：Parent 35 个、Child 137 个，平均 113 字，
页码覆盖 100%。样例文档较短，真实教材/制度文档会更接近 300~500 字区间。

## 六、入库与检索（BGE-M3 召回 + BGE-Reranker 精排）

```
python scripts/download_embedding_model.py    # 首次：下载 BGE-M3 到 models/bge-m3（约 2.2GB）
python scripts/download_reranker_model.py     # 首次：下载 Reranker 到 models/reranker/（约 2.1GB）
python scripts/init_db.py                     # 建表 + 迁移 vector_status
python scripts/init_milvus.py                 # 建 elderly_knowledge 集合与索引
python scripts/build_index.py                 # Parent/Child 入 PG，Child 向量入 Milvus
python scripts/search_knowledge.py "老人跌倒后应该怎么处理"
python scripts/search_knowledge.py "老人跌倒后应该怎么处理" --no-rerank   # 对比：只看召回
```

两个下载脚本都走 hf-mirror 且支持断点续传，中断后重跑同一条命令即可。

分工：

| 存储       | 内容                                                        |
| ---------- | ----------------------------------------------------------- |
| PostgreSQL | 文档主表 + Parent/Child 原文 + 完整元数据（溯源、权限、重建向量） |
| Milvus     | 仅 Child：dense_vector(1024) + sparse_vector + 检索过滤字段   |

- 入库顺序固定「先 PG（pending）→ 再 Milvus → 成功后置 synced」，失败会写 `vector_status=failed`。
- Parent 不做向量化，`vector_status=na`。
- 检索三段式：BGE-M3 同时出 dense + sparse → 双路召回 → RRF 融合 →
  BGE-Reranker 精排 top-N → 按 `parent_id` 回 PG 取 Parent 补上下文。
- 过滤：`org_id` 是硬条件，另可按 `knowledge_type` / `permission_level` / 时效过滤；
  角色（applicable_role）在检索结果侧过滤，避免依赖 Milvus 的数组语法版本差异。

### 精排（BGE-Reranker-large）

| 阶段 | 手段 | 特点 |
| ---- | ---- | ---- |
| 召回 | dense（语义）+ sparse（关键词/条款号）双路，RRF 融合 | 向量可离线算好，快、召回全，但排序粗 |
| 精排 | Cross-Encoder 把「问题 + 候选」拼一起过模型，输出 0~1 相关性 | 准，但必须在线推理，只对 top-N 候选做 |

- 开关：`RETRIEVAL_USE_RERANKER`（全局）或 `search(use_rerank=False)`（单次），
  关掉后用 RRF 顺序，链路不中断。
- 候选数：`RETRIEVAL_RERANK_CANDIDATES`（默认 20）——候选越多越准、越慢；
  CPU 实测 20 条候选约 6~8 秒（模型首次加载另需 10 秒左右），按需下调到 10。
- 阈值：`RETRIEVAL_RERANK_MIN_SCORE` 可丢掉明显不相关的候选（默认 0，不丢弃）。
- 精排模型权重加载失败（缺文件、显存不足）会自动降级为 RRF 顺序并打 warning。
- 实测「老人跌倒后应该怎么处理」：RRF 第 2/5/6 名被精排提到第 1/2/3 名（0.993 / 0.991 / 0.980）。

## 七、问答接口（FastAPI）

```
python scripts/serve_api.py                 # 默认 127.0.0.1:8000，接口文档 /docs
python scripts/serve_api.py --port 8080 --no-warmup
```

| 接口 | 说明 |
| ---- | ---- |
| `POST /api/v1/qa/search` | 只检索，返回命中 Child + 溯源信息（调试召回、给 Agent 自行组 Prompt） |
| `POST /api/v1/qa/ask` | 检索 + 生成，返回答案、引用与上下文 |
| `GET /health`（`/api/v1/health`） | PostgreSQL / Milvus / 两个模型 / LLM 的状态 |

```
curl -X POST http://127.0.0.1:8000/api/v1/qa/ask \
  -H "Content-Type: application/json" \
  -d '{"query":"卧床老人如何预防压疮","top_k":3,"roles":["caregiver"]}'
```

- 请求参数：`query`（必填）、`org_id`、`top_k`、`knowledge_types`、`roles`、
  `doc_ids`、`permission_levels`、`use_rerank`、`include_parent`、`history`（多轮）、`use_llm`。
- 响应：`sources[]` 带 `index / document_name / page / score / rerank_score / content / parent_content`，
  `answer` 中的 `[1][2]` 与 `sources[].index` 对应；`context` 是拼好的上下文，可直接喂给任意大模型。
- LLM 走 OpenAI 兼容协议（`.env` 配 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`），
  支持 vLLM、Ollama、通义、DeepSeek；未配置时 `mode=retrieval_only`，只返回检索结果，
  `answer=null` 但 `context` 照常返回，上层可以自己接模型。
- 生成失败（超时、鉴权错）不会丢检索结果：`mode=llm_failed` + `llm_error`。
- 启动默认预热两个模型（`API_WARMUP`），首个请求不必等加载；模型占内存，`workers` 保持 1。

### 前端页面（Streamlit）

```
python scripts/serve_api.py     # 终端 A：接口服务 8000
python scripts/serve_ui.py      # 终端 B：页面 8501（改端口加 --port 8600）
```

`app/ui/streamlit_app.py`：对话式问答，答案下方按 `[1][2]` 展开引用
（文档名 + 页码 + 精排分 + Child 原文 + Parent 上下文）；
侧边栏可调接口地址、`top_k`、知识分类、适用角色、精排开关，
支持"只检索不生成"调试召回、多轮历史、服务状态检查。
页面只是接口的一层壳，业务逻辑全在 `/qa/ask`、`/qa/search` 里，改逻辑不用动前端。

## 八、manifest.json

字段与 `knowledge_documents` 表一一对应，入库脚本直接读取：

`org_id` / `doc_id` / `document_name` / `file_path` / `file_type` / `knowledge_type` /
`sub_type` / `document_type` / `applicable_role` / `permission_level` / `region` /
`publish_date` / `version` / `effective_status`

## 九、配套验证问题

纯 RAG：卧床老人如何预防压疮？／入住需要办理哪些手续？／护理员交接班要注意什么？

纯 Tool：张大爷最新血压是多少？／张大爷今天服药了吗？／张大爷昨天接受了哪些护理？

RAG + Tool：张大爷最近血压变化如何，需注意哪些健康管理事项？／
李奶奶今天有没有漏服药物，机构应如何处理？／某位老人的护理等级对应哪些日常护理要求？
