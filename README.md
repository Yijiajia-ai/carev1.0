# 养老智能体 v1.0（care_agent）

按《整体架构》方案实现的养老机构智能体**基础架构骨架**：
一个编排层 + 四个子智能体 + 一套知识库 + 一套业务数据层 + 一套安全治理层。

设计思路见 **[DESIGN.md](./DESIGN.md)**。

---

## 快速开始

零依赖，直接跑：

```bash
python -m care_agent.demo
```

会依次演示 9 个场景（护理知识问答、家属查活动、健康数据、健康+预警+活动联动、
报名、签到回流、敏感操作转人工、越权拒绝、老人端），并打印每个请求的节点链路与审计日志。

代码里调用：

```python
from care_agent import handle
from care_agent.schemas.common import Role

result = handle("李奶奶今天适合外出活动吗",
                actor_id="CG1001", role=Role.CAREGIVER,
                elder_id="E20261027001")
print(result["text"])
```

---

## 目录

```
care_agent/
├─ channels/        交互层：护理师端 / 家属端 / 老人端
├─ orchestration/   编排层：AgentState + 9 节点 + Orchestrator
├─ subagents/       子智能体层：四个智能体的配置与入口
├─ knowledge/      向量知识库 + 护理 SOP/预案/制度文档
├─ data/            业务数据层：档案/健康/活动/报名/工单
├─ security/        安全治理层：权限/审计/敏感转人工/隐私隔离
├─ tools/           工具层：六个业务接口适配器 + 预警规则引擎
├─ integrations/    外部数据：IoT / HIS·SaaS / 排班
└─ schemas/         统一数据契约
```

---

## 可选依赖

骨架默认不依赖第三方库，以下按需安装：

```bash
pip install langgraph              # 启用 StateGraph 引擎（build_langgraph）
pip install sentence-transformers  # 启用语义检索（自动替换内置 BM25）
pip install fastapi uvicorn        # 启用 HTTP 服务（create_app）
```

启用 HTTP 服务：

```python
# main.py
import uvicorn
from care_agent import create_app

app = create_app()
if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
```

### 启动后访问哪个地址

`http://127.0.0.1:8000` 是**服务根**，`/v1` 只是接口聚类的**前缀**，不是可访问端点——
直接打开 `http://127.0.0.1:8000/v1` 会看到 404，这是正常的。正确的入口是：

| 地址 | 说明 |
|---|---|
| http://127.0.0.1:8000/docs | **Swagger 交互文档**。先 `POST /v1/auth/login`，再点右上角 **Authorize** 填入 `Bearer <token>` |
| http://127.0.0.1:8000/ | 服务索引（版本、可用入口） |
| http://127.0.0.1:8000/v1 | 接口清单（不承载业务，仅导航） |
| http://127.0.0.1:8000/healthz | 健康检查 |

### 登录与鉴权

业务接口全部需要 JWT：先登录，再在请求头带 `Authorization: Bearer <access_token>`。

```bash
# 1) 登录（公开接口）
curl -X POST http://127.0.0.1:8000/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"liu","password":"123456"}'

# 2) 业务请求（把返回的 access_token 填进来）
curl -X POST http://127.0.0.1:8000/v1/ask \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <access_token>" \
  -d '{"query":"李奶奶今天适合外出活动吗","elder_id":"E20261027001"}'
```

浏览器调试也可用查询串版本（同样需要 Authorization 头）：

```
http://127.0.0.1:8000/v1/ask?query=李奶奶今天适合外出活动吗&elder_id=E20261027001
```

主要端点（除 `/v1/auth/login` 外均需 Bearer Token）：

| 方法 | 路径 | 对应方案接口 |
|---|---|---|
| POST | `/v1/auth/login` | 登录，签发 JWT |
| GET | `/v1/auth/me` | 当前用户 + 三表联查出的可访问老人 |
| POST | `/v1/ask` | 统一问答入口（Orchestrator） |
| GET | `/v1/ask?query=…` | 同上，调试用 |
| GET | `/v1/elders/{id}` | 接口 1 老人档案 |
| GET | `/v1/elders/{id}/health` | 接口 3 健康数据 |
| GET | `/v1/activities` | 接口 5 活动查询 |
| POST | `/v1/activities/{id}/actions` | 接口 6 报名/取消/签到（JSON body） |
| GET | `/v1/audit` | 审计日志（仅管理员） |

写操作示例（`action` 取 `register` / `cancel` / `checkin`）：

```bash
curl -X POST http://127.0.0.1:8000/v1/activities/ACT20261027003/actions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer <access_token>" \
  -d '{"elder_id":"E20261027001","action":"register","operator_id":"CG1001","reason":"老人主动要求参加"}'
```

---

## Streamlit 前端（浏览器访问）

前端（`streamlit_app.py`）通过 HTTP 调用上面的 FastAPI 服务，先启动后端，再启动前端：

```bash
# 终端 1：后端（8000）
python main.py

# 终端 2：前端（8501）
python -m streamlit run streamlit_app.py --server.port 8501
```

浏览器打开前端地址后先看到**登录页**，输入用户名密码即可；身份与可访问老人由后端 JWT 与三张表决定，前端不再自报角色，侧边栏只能修改 API 基址与接入渠道。

| 地址 | 说明 |
|---|---|
| http://localhost:8501 | **Streamlit 前端页面**（登录 / 问答 / 档案 / 健康 / 活动 / 审计） |
| http://127.0.0.1:8000/docs | Swagger 接口文档 |

安装依赖时请把缓存放到 D 盘，避免落到 C 盘：

```powershell
$env:PIP_CACHE_DIR="D:\study\tmp\pip_cache"
python -m pip install -r requirements.txt
```

---

## 演示数据

| 老人 | 房间 | 护理等级 | 风险标签 |
|---|---|---|---|
| 李奶奶 `E20261027001` | 302 | 二级照护 | 跌倒风险、高血压 |
| 王爷爷 `E20261027002` | 305 | 三级照护 | 糖尿病 |
| 张奶奶 `E20261027003` | 401 | 一级照护 | — |

李奶奶近三日收缩压 162→165→168，用于触发"连续 3 次收缩压 > 160"的预警规则。

登录账号（`care_agent/data/sqlite_db.py` 首次访问自动造数据）：

| 用户名 | 密码 | 角色 | 可访问老人（来自三表联查） |
|---|---|---|---|
| `admin` | `admin123` | 管理员 | 全部 |
| `liu` | `123456` | 护理师 | 李奶奶、王爷爷 |
| `chen` | `123456` | 护理师 | 王爷爷、张奶奶 |
| `zhao` | `123456` | 运营 | A栋 / B栋老人 |
| `family1` / `family2` | `123456` | 家属 | 李奶奶 |
| `family3` | `123456` | 家属 | 王爷爷 |
| `elder1` | `123456` | 老人 | 本人（李奶奶） |

---

## 当前边界

- 所有外部服务（大模型、向量库、企微、IoT）均为可选适配器，默认走 mock；
- 模型生成默认关闭：设置 `CARE_LLM_API_KEY` 后通过 DashScope 兼容模式调用 `qwen-plus`，把子智能体提示词与知识库/业务数据交给模型生成回答；未配置时回退模板拼装；
- 老人端硬件（语音音箱、床头屏、一键呼叫）按方案标注仅预留适配位；
- 老人档案 / 活动 / 健康等业务数据落内存，重启即恢复初始状态；
- 用户、老人、用户-老人关系落 SQLite（`care_agent/data/care.db`），可用 `CARE_DB_PATH` 覆盖；
- JWT 默认密钥仅供开发，生产请设置 `CARE_JWT_SECRET`。

---

## 回归测试

```bash
python -m unittest tests.test_auth_api -v
python -m care_agent.demo
```
