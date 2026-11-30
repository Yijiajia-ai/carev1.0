# 养老智能体 · 代码设计思路

> 本文档对应《整体架构》方案，说明**代码是怎么把方案落成骨架的**。
> 范围严格限定在方案已给出的内容：一个编排层 + 四个子智能体 + 一套知识库 + 一套业务数据层 + 一套安全治理层。
> 不新增智能体、不新增业务能力，只解决"这些组件如何组织、如何调用、边界在哪"。

---

## 1. 设计目标与约束

| 目标 | 落地方式 |
|---|---|
| 基础架构先行，不要求直接可运行 | 所有外部依赖（模型、向量库、IoT、企微）都是**可选适配器**，默认走 mock；核心链路可跑通 |
| 四个智能体共享同一套档案与权限 | 老人档案、权限、工具注册表是**全局单例**，四个智能体只声明自己能调哪些工具 |
| 敏感结论不自动决策 | 双层拦截：意图识别阶段识别敏感动作 + 工具层强制校验工单号 |
| 每条结论可溯源 | `AnswerBlock.sources` + `data_as_of`，知识带文档名、数据带来源系统与时间戳 |
| 换模型/换库/换业务系统不改上层 | 三层抽象：`Embedder` / `Repository` / `ToolSpec` |

**设计基线**：Python 3.10+ 标准库即可 `import` 全部模块并跑通 mock 链路；
`langgraph`、`sentence-transformers`、`fastapi` 均为可选，缺失时自动降级，不阻断主流程。

---

## 2. 架构总览：五层与代码的映射

```
┌─ 交互层         care_agent/channels/         护理师端 / 家属端 / 老人端
├─ 智能体编排层   care_agent/orchestration/    Orchestrator + 9 个节点
├─ 子智能体层     care_agent/subagents/        4 个子智能体（意图归属+工具白名单+提示词）
├─ 知识与数据层   care_agent/knowledge/ + data/ 向量知识库 + 业务库 + 外部数据
└─ 安全治理层     care_agent/security/         权限 / 审计 / 敏感转人工 / 溯源 / 隐私隔离
                  care_agent/schemas/          贯穿五层的统一数据契约
```

一个请求的完整路径：

```
用户提问
  → Channel（构造 PermissionScope + InboundMessage）
  → Orchestrator.handle()
       intent_router → permission_check → [子智能体节点…] → human_review? → response_formatter
  → Channel.render()（按端能力渲染：卡片 / 纯文本 / 语音播报）
```

**为什么权限在编排层而不是各端**：三个端各有登录态，如果在端上做校验，就会有三份实现，
迟早出现某个端漏判。所以端只负责"构造 scope"，校验统一在 `permission_check` 节点 + 工具层各做一次。

---

## 3. 智能体编排层

### 3.1 为什么用状态机而不是 if-else

方案指定用 LangGraph 实现状态机。骨架按同样的**状态 + 节点 + 条件边**三要素实现，
但不引入依赖：`AgentState` 是 TypedDict，节点是 `state -> partial_state` 的纯函数，
`decide_next(state)` 充当条件边。

这样做的收益：
- 节点可单测、可重放、可打印完整轨迹（`result["trace"]` 直接给出链路）；
- `build_langgraph()` 可以把同一批节点原样装进 `StateGraph`，行为一致，随时切换。

### 3.2 九个节点与方案原词的对应

| 节点 | 文件 | 职责 | 关键约束 |
|---|---|---|---|
| `intent_router` | `nodes/intent_router.py` | 识别意图，支持多意图队列 | 规则优先、LLM 兜底；同时做敏感动作初筛 |
| `permission_check` | `nodes/permission_check.py` | 老人维度 + 能力维度双校验 | 越权直接拒绝，**不转人工**（避免打满队列） |
| `knowledge_retriever` | `nodes/knowledge_retriever.py` | 护理知识检索 | 返回片段/来源/适用场景/是否需确认 |
| `health_data_fetcher` | `nodes/health_data_fetcher.py` | 健康数据查询 | 趋势在工具层算好，不让模型算数；按角色裁剪字段 |
| `alert_evaluator` | `nodes/alert_evaluator.py` | 异常预警评估 + 建工单 | 只产出待确认任务，**不产出诊断** |
| `activity_fetcher` | `nodes/activity_fetcher.py` | 活动查询 | 只给"适老提示"，不做适老判定 |
| `action_executor` | `nodes/action_executor.py` | 报名/取消/签到 | 操作人+时间+原因三要素齐全才执行 |
| `human_review` | `nodes/human_review.py` | 人工确认节点 | 生成待确认工单，指派到具体角色 |
| `response_formatter` | `nodes/response_formatter.py` | 组装回答 | 只拼装，不新增业务判断 |

方案的七步流程与代码的对应：

| 方案步骤 | 代码位置 |
|---|---|
| 1 用户输入自然语言 | `channels/base.py: InboundMessage` |
| 2 意图识别 | `nodes/intent_router.py` + `orchestration/router.py` |
| 3 权限校验 | `nodes/permission_check.py` + `tools/base.py:invoke` |
| 4 路由子智能体、调用工具 | `graph.py:decide_next` 按 `pending_intents` 队列路由 |
| 5 生成回答（来源/数据时间/按钮） | `nodes/response_formatter.py` |
| 6 必要时转人工 | `nodes/human_review.py` + `security/sensitive.py` |
| 7 记录审计日志 | `security/audit.py`，每个节点与每次工具调用各写一条 |

### 3.3 状态字段设计

`AgentState` 分四组，全部可序列化（便于断点续跑与审计回放）：

```
输入组   trace_id / query / channel / scope / elder_id
路由组   intent / pending_intents / done_intents / sensitive_action
结果组   elder_profile / knowledge_result / health_result
         / alert_result / activity_result / action_result
控制组   need_human / human_review_done / review_ticket / answer
         / visited / errors / step / suspend_registration
```

`pending_intents` 是**多智能体联动的核心**：一次提问产生的意图排成队列，
按"知识 → 健康 → 预警 → 活动 → 写操作"的固定顺序消费。
顺序不是随意的 —— 它保证在回答"能不能参加"之前，风险和事实已经就位。

### 3.4 决策函数

`decide_next` 是整个系统的控制中枢，七条规则，每条都能指回方案某一句：

```python
1 未识别意图        → intent_router
2 未校验权限        → permission_check
3 权限不通过        → response_formatter（直接拒绝）
4 高危敏感动作      → human_review（先转人工，不查数据）
5 有待处理意图      → 对应取数节点（写操作需先取活动上下文）
6 需人工且未走完    → human_review
7 收口             → response_formatter
```

第 4 条区分了两类敏感动作：
- **高危**（护理等级变更、用药调整、送医建议、家属重大通知）→ 先转人工，不允许模型"顺手"给结论；
- **事实依赖型**（活动适老判定）→ 先把活动和体征查清楚，再转人工，把证据一起交给护理师。
  这正是方案里"建议由护理师确认行动能力"的做法。

---

## 4. 子智能体层

四个智能体不是四套代码，而是**四份配置**（`AgentProfile`）：

```python
AgentProfile(
    key, display_name,
    intents,        # 负责哪些意图
    tool_names,     # 工具白名单（不是全量）
    system_prompt,  # 行为边界与输出结构
    guardrails,     # 硬边界，写进 prompt 也用于代码审查
    entry_node,     # 由哪个节点执行
)
```

| 智能体 | 负责意图 | 工具白名单 | 硬边界 |
|---|---|---|---|
| 护理知识问答 | `knowledge_qa` | `search_knowledge`、`get_elder_profile` | 不答超出知识库的操作；用药/诊断转人工 |
| 健康数据查询 | `health_query` | `query_health`、`get_elder_profile` | 不下诊断；必带数据时间与来源 |
| 异常预警转人工 | `alert_eval` | `evaluate_alert`、`create_work_order`、`send_notification`、`query_health` | 一律 `need_human=True`；只产出待确认任务 |
| 日常活动查询 | `activity_query`、`action` | `query_activities`、`query_activity_rules`、`activity_action` | 不做适老判定；写操作必须留痕 |

**共享机制**：四个智能体共用同一份老人档案接口、同一套权限校验、同一个工具注册表。
"共享"不是靠约定，而是靠代码结构 —— 工具只能通过 `tool_registry.invoke()` 调用，
那里是唯一的权限与审计卡点。

`AgentRegistry.for_intent()` 可以让编排层查询"这个意图归谁",
`function_schemas()` 只暴露白名单内的工具给 LLM，避免模型调用越界工具。

---

## 5. 知识与数据层

### 5.1 两个库，职责分开

| | 存什么 | 检索方式 | 代码 |
|---|---|---|---|
| 向量知识库 | 护理 SOP、应急预案、培训材料、机构制度、活动规则 | 语义/关键词检索，带来源 | `knowledge/` |
| 业务数据库 | 老人档案、健康档案、护理记录、活动日历、报名签到、工单 | 结构化查询 | `data/` |

分开的原因：知识是**非结构化、低频更新、需要溯源**；业务数据是**结构化、高频读写、需要事务**。
混在一起会导致每次查档案都要过一遍向量检索。

### 5.2 检索实现的降级设计

方案建议 `SentenceTransformers + 向量数据库`。骨架保留了这个接口，同时提供零依赖实现：

```
Embedder（抽象）
├─ SentenceTransformersEmbedder   mode=dense   → 余弦相似度   （生产）
└─ CharNgramEmbedder              mode=sparse  → BM25 + 标题加权（默认，无需模型）
```

`build_embedder()` 先尝试加载 SentenceTransformers，失败静默降级。
换 FAISS/Milvus 只需实现 `VectorStore` 三个方法，上层 `VectorKnowledgeBase` 不动。

两个实现细节值得记录：
1. **稀疏模式用 BM25 而不是余弦**：字符 n-gram 词袋在长文档上会被长度稀释，余弦排序不准；
2. **标题/类型/适用场景命中加权**：让"高血压"落到《高血压应急预案》，而不是正文提到"血压异常"的活动规则。

### 5.3 知识文档的维护方式

Markdown + 极简 front matter，运营人员可直接维护：

```markdown
---
doc_id: KB-SOP-001
doc_type: 护理SOP
title: 跌倒应急处置标准流程
applicable_scene: 跌倒处置, 应急预案, 夜间跌倒
need_human: true
---
```

`doc_type` 对应方案的四类知识；`applicable_scene` 对应接口返回的"适用场景"字段；
`need_human` 表示"执行前建议人工确认"，会被带到回答里。

### 5.4 仓储抽象

`data/repositories.py` 定义 6 个 Repository 接口 + Mock 实现。
接真实 HIS / 养老 SaaS 时新增一个实现并在 `Repositories` 里替换，
编排层与工具层代码零改动。

---

## 6. 统一数据契约

`schemas/` 对应方案的六个接口，字段严格对齐方案示例 JSON：

| 接口 | 请求 | 响应（方案要求字段） |
|---|---|---|
| 1 老人档案 | `elder_id` | `name / room / care_level / risk_tags / authorized_family` |
| 2 护理知识检索 | `query / top_k / filters` | `答案片段 / 来源文档 / 适用场景 / 是否需要人工确认` |
| 3 健康数据查询 | `elder_id / metrics / start_date / end_date` | `指标列表 / 时间序列 / 异常标记 / 数据来源和时间戳` |
| 4 异常预警 | `elder_id / window_hours` | `alert_type / level / trigger_rule / suggested_action` |
| 5 活动查询 | `date / building / activity_type` | `名称 / 时间 / 地点 / 名额 / 报名状态 / 适老提示` |
| 6 报名取消 | `elder_id / activity_id / action / operator_role / operator_id` | 操作结果 + `operated_at / reason` |

两个刻意的设计：

1. **`AlertResult` 没有 `diagnosis` 字段** —— 结构上就不允许预警输出诊断，这是方案
   "预警不直接下诊断，只生成待确认任务"的物理约束，比写文档更可靠。
2. **`ActivityActionRequest.reason` 为必填校验** —— 写操作三要素（操作人/时间/原因）在
   工具层强制检查，缺一个就拒绝执行。

---

## 7. 四组联动场景如何落地

方案列了四组联动，代码里都不是特判，而是靠"意图队列 + 共享工具"自然产生：

### 7.1 护理知识 + 活动查询
**问**：李奶奶能参加下午的手工课吗
**链路**：`knowledge_qa`（活动规则）→ `activity_query`（活动详情）→ `human_review`
**代码**：`router.rule_based` 对"能…参加"补入 `KNOWLEDGE_QA`；
`human_review` 收集活动强度与老人风险标签，输出"建议由护理师确认行动能力"。

### 7.2 健康数据 + 活动查询
**问**：李奶奶今天适合外出活动吗
**链路**：`health_query` → `alert_eval`（异常时）→ `activity_query` → `human_review`
**代码**：`_CROSS_HEALTH_ACTIVITY` 正则把健康意图并入队列；
`activity_fetcher` 把 `suspend_registration` 写进返回体。

### 7.3 异常预警 + 活动查询
触发预警后 `alert_evaluator` 设置 `suspend_registration=True`，
`action_executor` 看到该标记就拒绝自动报名并转人工 —— 对应方案"暂停自动报名、建议调整活动安排"。

### 7.4 活动 + 健康档案回流
签到成功后 `action_executor._feedback_to_health()` 往健康档案写一条
`activity_participation`（活动 id、名称、时长）。
只写事实，不写"情绪/认知评估结论" —— 评估留给照护计划会议。

---

## 8. 安全治理层

方案给了五项能力，逐项对应：

| 能力 | 实现 | 关键点 |
|---|---|---|
| 角色权限 | `security/rbac.py` | 角色→能力表集中一处；家属额外校验绑定关系 |
| 操作审计 | `security/audit.py` | JSONL 双写（内存 + 文件）；敏感字段脱敏后落盘；审计失败不阻断业务 |
| 敏感结论转人工 | `security/sensitive.py` | 关键词 + 正则句式双路识别；高危先转、事实型后转 |
| 回答溯源 | `schemas/common.py: Source` | 文档来源带 title/doc_type/page；数据来源带 `data_system/captured_at` |
| 隐私隔离 | `security/privacy.py` | 指标分级 `raw/hint`；家属只拿提示，不拿数值与异常明细 |

### 8.1 权限矩阵（对齐方案表格）

| 角色 | 健康数据 | 护理记录 | 活动报名 | 预警处理 | 活动统计 | 审计 | 权限配置 |
|---|---|---|---|---|---|---|---|
| 护理师 | ✅ 本区域 | ✅ | ✅ | ✅ | — | — | — |
| 运营人员 | — | — | — | — | ✅ | — | — |
| 家属 | 仅提示 | — | — | — | — | — | — |
| 老人 | — | — | ✅ 本人 | — | — | — | — |
| 管理员 | ✅ 全量 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

### 8.2 敏感操作的三个卡点

方案说五类敏感操作"不能由智能体单独决定"。代码里设了三道：

1. **识别**：`intent_router` 调 `requires_human_review()`，命中即置 `sensitive_action`；
2. **阻断**：`decide_next` 对高危动作先跳 `human_review`，不进入取数节点；
3. **工具层兜底**：`tool_registry.invoke` 检查 `ToolSpec.sensitive`，
   无工单号直接抛 `ToolPermissionError` —— 即使有人绕过编排层直接调工具，也发不出去。

第 3 条是关键：**校验放在最底层，才不可能被上层逻辑绕过**。

### 8.3 工单的两层结构

| 结构 | 谁看 | 用途 |
|---|---|---|
| `WorkOrder`（`data/`） | 护理站、运营 | 业务处置工单，有状态流转（open/processing/closed） |
| `HumanReviewTicket`（`schemas/`） | 对话链路 | 本轮问答的人工确认节点，携带已查到的事实 |

分开的原因：业务工单是机构资产（要进统计、要复盘），对话工单是本轮回答的一部分（要带证据给护理师）。
预警场景两者都有：先建业务工单，再由 `human_review` 建确认票并关联工单号。

---

## 9. 目录结构

```
care_agent-v1.0/
├─ DESIGN.md                    本文档
├─ README.md                    快速开始
├─ requirements.txt             可选依赖说明
└─ care_agent/
   ├─ __init__.py               handle() 便捷入口 + create_app()（转发到 api.py）
   ├─ api.py                    HTTP 接入层（FastAPI，pydantic 模型在模块级）
   ├─ config.py                 全局配置（模型/向量库/预警阈值/特性开关/MVP阶段）
   ├─ demo.py                   端到端演示（9 个场景）
   ├─ schemas/                  ★ 统一数据契约（对应六个接口）
   │  ├─ common.py              角色/能力/意图/敏感动作/来源/审计/工单/回答
   │  ├─ elder.py  knowledge.py  health.py  alert.py  activity.py
   ├─ security/                 ★ 安全治理层
   │  ├─ rbac.py                角色→能力表、区域与绑定校验
   │  ├─ sensitive.py           敏感动作识别、转人工判定
   │  ├─ audit.py               审计 JSONL 双写
   │  └─ privacy.py             指标分级、字段级脱敏
   ├─ data/                     ★ 业务数据层
   │  ├─ models.py              内部表结构
   │  ├─ repositories.py        6 个仓储接口 + Mock 实现
   │  └─ mock_db.py             演示数据（李奶奶 E20261027001 等）
   ├─ knowledge/                ★ 向量知识库
   │  ├─ vector_store.py        Embedder/VectorStore/知识库门面
   │  ├─ ingestion.py           文档切块入库
   │  └─ docs/*.md              SOP/应急预案/培训材料/制度/活动规则
   ├─ tools/                    ★ 工具层（六个接口的适配器 + 规则引擎）
   │  ├─ base.py                ToolRegistry：唯一的权限与审计卡点
   │  ├─ rule_engine.py         血压/心率/离床/漏服 四条规则
   │  ├─ elder_api.py  knowledge_api.py  health_api.py
   │  ├─ alert_api.py  activity_api.py   notify.py
   ├─ orchestration/            ★ 编排层
   │  ├─ state.py               AgentState
   │  ├─ router.py              意图识别（规则 + LLM 兜底）
   │  ├─ graph.py               Orchestrator + decide_next + LangGraph 装配
   │  └─ nodes/                 九个节点
   ├─ subagents/                ★ 子智能体层（四份配置）
   ├─ channels/                 ★ 交互层（护理师/家属/老人三端）
   └─ integrations/             ★ 外部数据（IoT / HIS·SaaS / 排班）
```

---

## 10. 运行方式

```bash
# 端到端演示（零依赖）
python -m care_agent.demo

# 知识库灌库（可选，默认懒加载）
python -m care_agent.knowledge.ingestion
```

可选依赖：

```bash
pip install langgraph              # 启用 StateGraph 引擎（build_langgraph()）
pip install sentence-transformers  # 启用语义检索（自动替换 BM25）
pip install fastapi uvicorn        # 启用 HTTP 服务（create_app()）
```

---

## 11. 关键取舍

| 取舍 | 选择 | 原因 |
|---|---|---|
| 数据契约用 dataclass 还是 pydantic | dataclass | 骨架阶段零依赖优先；`asdict()` 即可序列化。HTTP 入参用 pydantic，但模型必须放**模块级**（`api.py`）——写在 `create_app()` 内部会因 ForwardRef 解析失败导致 `/openapi.json` 500、Swagger 打不开 |
| 编排用 LangGraph 还是自研循环 | 两者都留 | 自研循环便于打印轨迹与调试；`build_langgraph()` 复用同一批节点，随时切换 |
| 检索默认用什么 | BM25 + 标题加权 | 没装模型时也要能用；语义检索装上即生效，接口不变 |
| 意图识别规则还是 LLM | 规则优先 | 养老场景问法集中，规则准且可解释；LLM 只做兜底，降成本与不确定性 |
| 权限校验放哪 | 编排层 + 工具层双卡 | 单点校验容易被新入口绕过；工具层是最后一道闸 |
| 趋势摘要谁算 | 工具层 | 让模型做数值比较容易算错且不可溯源；结构化算好再交给模型组织语言 |
| 家属看健康数据 | 只给提示 | 方案要求"非敏感健康提示"；指标分级表 `raw/hint` 硬编码，新增指标必须显式声明 |

---

## 12. 与方案的对齐检查

| 方案要点 | 代码位置 | 状态 |
|---|---|---|
| 交互层三端 | `channels/caregiver.py`、`family.py`、`elder.py` | ✅ 三端均有适配器，老人端按方案标注为后期扩展，仅预留适配位 |
| 编排层 Orchestrator | `orchestration/graph.py` | ✅ |
| 意图识别四分类 | `orchestration/router.py` | ✅ 另加 `action` 处理写操作 |
| 权限校验 | `nodes/permission_check.py` | ✅ |
| 九个节点 | `orchestration/nodes/` | ✅ 名称与方案逐一对应 |
| 四个子智能体 | `subagents/` | ✅ 能力与工具对齐方案表格 |
| 向量知识库四类文档 | `knowledge/docs/` | ✅ SOP/应急预案/培训材料/制度 + 活动规则 |
| 业务数据库六类 | `data/models.py` | ✅ 档案/护理记录/活动日历/报名签到/工单（+健康档案） |
| 外部数据三类 | `integrations/` | ✅ IoT / HIS·SaaS / 排班，均为适配器 |
| 五个角色权限 | `security/rbac.py` | ✅ 按方案表格实现 |
| 五类敏感操作 | `security/sensitive.py` | ✅ 全部识别并转人工 |
| 回答溯源 | `response_formatter` + `Source` | ✅ |
| 隐私隔离 | `security/privacy.py` | ✅ |
| 审计日志 | `security/audit.py` | ✅ 提问/工具/结果/人工干预四类均记录 |
| 六组接口 | `schemas/` + `tools/` | ✅ 字段对齐方案示例 |
| 四组联动 | 见第 7 节 | ✅ 四组均通 |
| LangGraph 状态机 | `graph.py:build_langgraph` | ✅ 可选启用 |
| 技术栈建议 | `config.py` | ✅ 模型/向量库/推送通道均可在配置中切换 |
| MVP 三阶段 | `config.py: feature_flags` | ✅ 按方案拆分开关 |

**未实现（明确留白，属方案后期内容）**：
- 老人端硬件对接（语音音箱、床头屏、一键呼叫）—— 方案标注"后期可扩展"，仅保留 `SpeakerChannel`/`BedheadScreenChannel` 适配位；
- IoT 实时流接入 —— 方案列入第三阶段，`integrations/iot.py` 提供拉取式适配器；
- 真实模型调用与向量库落地 —— 需密钥与部署环境，接口已就位。

---

## 13. MVP 阶段与开关

方案给了三阶段优先级，`config.py` 用特性开关表达，便于按阶段裁剪上线范围：

```python
"knowledge_qa": True        # 第一阶段
"activity_query": True      # 第一阶段
"health_query": True        # 第一阶段
"alert_handoff": True       # 第二阶段
"activity_register": True   # 第二阶段
"family_digest": True       # 第二阶段
"iot_binding": False        # 第三阶段
"activity_elder_hint": True # 第三阶段
"multi_agent_loop": False   # 第三阶段
```
