"""节点 10：llm_answer —— 用提示词 + 模型生成回答（可选）。

位置：在 response_formatter 之前。
- 健康/知识类意图：使用「健康建议」专用提示词，把带编号来源的知识片段、
  老人健康数据、异常预警结构化拼成上下文，交给大模型生成建议。
- 其他意图：沿用对应子智能体的 system_prompt。

未配置 LLM（api_key 为空）或调用失败时返回空更新，
response_formatter 自动回退到原有模板拼装，主链路不受影响。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from ...llm.client import chat, is_enabled
from ...schemas.common import Intent
from ...security.audit import audit_logger, digest
from ...subagents import agent_registry
from .base import scope_of

DATA_KEYS = (
    "knowledge_result", "health_result", "alert_result",
    "activity_result", "action_result",
)

# 只对健康/知识类意图使用；要求引用来源编号、不下诊断、不给剂量
HEALTH_ADVICE_SYSTEM_PROMPT = """你是养老机构的健康照护建议助手。
请依据提供的【检索资料】和【老人健康数据】回答，并遵守：
1. 只使用资料里出现的事实，资料没写的不要编造。
2. 每条建议末尾用 [n] 标注依据的资料编号；引用多条用 [1][2]。
3. 不做诊断、不判断病情轻重、不给药物剂量；涉及用药/送医/护理等级变更，写"建议由护理师或医护判断"。
4. 先给结论与建议（分条），再列"依据来源"，最后写注意事项。
5. 用中文，简洁、可执行。"""

HEALTH_INTENTS = (Intent.HEALTH_QUERY, Intent.KNOWLEDGE_QA)

FALLBACK_SYSTEM = (
    "你是养老机构智能助手。只依据提供的资料回答，不臆测、不下诊断、"
    "不替护理师做处置决定。回答简洁，注明来源与时间。"
)


def _intent_of(state: Dict[str, Any]) -> Optional[Intent]:
    raw = state.get("intent")
    if isinstance(raw, Intent):
        return raw
    if isinstance(raw, str):
        try:
            return Intent(raw)
        except ValueError:
            return None
    return None


def _system_prompt(intent: Optional[Intent]) -> str:
    if intent in HEALTH_INTENTS:
        return HEALTH_ADVICE_SYSTEM_PROMPT
    if intent:
        agents = agent_registry.for_intent(intent)
        if agents:
            return agents[0].profile.system_prompt
    return FALLBACK_SYSTEM


def _fmt_knowledge(knowledge: Dict[str, Any]) -> str:
    chunks = knowledge.get("chunks") or []
    if not chunks:
        return "（本次未检索到知识库资料）"
    lines: List[str] = []
    for i, chunk in enumerate(chunks, start=1):
        src = chunk.get("source") or {}
        title = src.get("title") or src.get("doc_id") or "知识库文档"
        doc_type = src.get("doc_type") or "护理知识"
        page = f"，第{src['page']}页" if src.get("page") else ""
        score = src.get("score")
        score_text = f"，相关度 {float(score):.3f}" if isinstance(score, (int, float)) else ""
        lines.append(f"[{i}] 《{title}》（类型：{doc_type}{page}{score_text}）")
        lines.append(str(chunk.get("text") or "")[:500])
    return "\n".join(lines)


def _fmt_health(health: Dict[str, Any]) -> str:
    if health.get("masked"):
        hints = "、".join(health.get("hints") or []) or "已记录"
        return f"健康提示：{hints}。{health.get('message', '')}"
    lines: List[str] = []
    if health.get("trend_summary"):
        lines.append(str(health["trend_summary"]))
    abnormal = health.get("abnormal_flags") or []
    if abnormal:
        lines.append("异常标记：" + "、".join(str(a) for a in abnormal))
    if health.get("data_as_of"):
        lines.append("数据时间：" + str(health["data_as_of"]))
    if health.get("message") and not lines:
        lines.append(str(health["message"]))
    return "\n".join(lines) or "（本次未查到健康数据）"


def _fmt_alert(alert: Dict[str, Any]) -> str:
    if not alert.get("triggered"):
        return "（本次未触发预警规则）"
    lines: List[str] = []
    for item in alert.get("alerts") or []:
        lines.append(
            f"· {item.get('trigger_rule', '')} → 建议：{item.get('suggested_action', '')}"
            f"（等级 {item.get('level', '')}）"
        )
    return "\n".join(lines) or "（预警信息为空）"


def _build_context(state: Dict[str, Any]) -> str:
    parts: List[str] = [f"【用户问题】\n{state.get('query', '')}"]

    knowledge = state.get("knowledge_result")
    if knowledge:
        parts.append(f"【检索资料】\n{_fmt_knowledge(knowledge)}")

    health = state.get("health_result")
    if health:
        parts.append(f"【老人健康数据】\n{_fmt_health(health)}")

    alert = state.get("alert_result")
    if alert:
        parts.append(f"【异常预警】\n{_fmt_alert(alert)}")

    activity = state.get("activity_result")
    if activity:
        try:
            body = json.dumps(activity, ensure_ascii=False, default=str)
        except Exception:
            body = str(activity)
        parts.append(f"【活动信息】\n{body[:1200]}")

    action = state.get("action_result")
    if action:
        try:
            body = json.dumps(action, ensure_ascii=False, default=str)
        except Exception:
            body = str(action)
        parts.append(f"【操作结果】\n{body[:800]}")

    if len(parts) == 1:
        parts.append("（本次未查到业务数据，请如实说明并建议联系护理主管）")

    parts.append("请按系统提示给出回答，建议末尾标注依据的资料编号 [n]。")
    return "\n\n".join(parts)


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    update: Dict[str, Any] = {"visited": list(state.get("visited", [])) + ["llm_answer"]}
    if not is_enabled():
        return update
    if not any(state.get(key) for key in DATA_KEYS):
        return update

    messages = [
        {"role": "system", "content": _system_prompt(_intent_of(state))},
        {"role": "user", "content": _build_context(state)},
    ]
    answer = chat(messages)
    if not answer:
        return update

    scope = scope_of(state)
    audit_logger.log(
        trace_id=state.get("trace_id", ""), actor_id=scope.actor_id, role=scope.role,
        stage="llm_answer", action="generate",
        result_digest=digest(answer), elder_id=state.get("elder_id"),
    )
    update["llm_answer"] = answer
    return update


__all__ = ["run", "HEALTH_ADVICE_SYSTEM_PROMPT"]
