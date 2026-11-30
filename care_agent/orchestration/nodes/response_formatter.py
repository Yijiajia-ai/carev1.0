"""节点 9：response_formatter —— 生成最终回复。

PDF 第 5 步："生成回答：附带来源、数据时间、操作按钮。"

这个节点只做"组装"，不做任何新的业务查询或判断：
- 每段结论后面紧跟它的来源，保证可溯源；
- 数据类结论必须带 data_as_of；
- 涉及人工确认时，明确写出"已转人工 + 工单号"。
"""

from __future__ import annotations

from typing import Any, Dict, List

from ...schemas.common import AnswerBlock, Capability, Source
from ...security.audit import audit_logger, digest
from .base import scope_of

MAX_CHUNK_CHARS = 160

# 面向用户的角色中文名（工单指派对象要用人话展示）
ROLE_LABELS = {
    "caregiver": "护理师",
    "operator": "运营人员",
    "family": "家属",
    "elder": "老人本人",
    "admin": "机构管理员",
}


def _fmt_knowledge(result: Dict[str, Any], sources: List[Source]) -> str:
    chunks = result.get("chunks", [])
    if not chunks:
        return f"知识库未命中：{result.get('message', '建议联系护理主管确认')}"
    lines = ["【护理知识】"]
    for i, c in enumerate(chunks[:2], 1):
        text = c["text"].replace("\n", " ")
        lines.append(f"{i}. {text[:MAX_CHUNK_CHARS]}")
        src = c["source"]
        tail = f"（来源：《{src['title']}》·{src['doc_type']}"
        if c.get("applicable_scene"):
            tail += f"｜适用：{c['applicable_scene']}"
        lines.append(tail + "）")
        sources.append(Source(**src))
    if result.get("need_human"):
        lines.append("说明：该内容执行前建议由护理主管确认。")
    return "\n".join(lines)


def _fmt_health(result: Dict[str, Any]) -> str:
    if result.get("masked"):
        hints = "、".join(result.get("hints", [])) or "已记录"
        return f"【健康提示】{hints}。{result.get('message', '')}"
    summary = result.get("trend_summary") or result.get("message", "")
    abnormal = result.get("abnormal_flags") or []
    text = f"【健康数据】{summary}"
    if abnormal:
        text += "\n异常标记：" + "、".join(abnormal) + "（需护理师复核，智能体不下诊断）"
    return text


def _fmt_alert(result: Dict[str, Any]) -> str:
    if not result.get("triggered"):
        return "【异常预警】当前窗口内未触发预警规则。"
    lines = ["【异常预警】触发规则："]
    for a in result.get("alerts", []):
        lines.append(f"· {a['trigger_rule']} → 建议：{a['suggested_action']}"
                     f"（等级 {a['level']}）")
    if result.get("work_order_ids"):
        lines.append("已生成工单：" + "、".join(result["work_order_ids"]))
    lines.append("说明：预警仅生成待确认任务，不构成诊断。")
    return "\n".join(lines)


def _fmt_activity(result: Dict[str, Any], buttons: List[Dict[str, str]],
                  can_register: bool) -> str:
    acts = result.get("activities", [])
    if not acts:
        return f"【活动】{result.get('message', '暂无活动')}"
    lines = ["【活动安排】"]
    for a in acts[:3]:
        status = "已报名" if a["registered"] else ("已签到" if a["checked_in"] else "未报名")
        lines.append(
            f"· {a['name']} {a['start_time']}-{a['end_time']} @ {a['location']}"
            f"（已报 {a['enrolled']}/{a['capacity']}，{status}）"
        )
        if a.get("elder_hint"):
            lines.append(f"  提示：{a['elder_hint']}")
        # 无报名权限的角色（家属/运营）不下发写操作按钮，避免点了才被拒
        if can_register:
            buttons.append({"text": f"报名 {a['name']}", "action": "register",
                            "activity_id": a["activity_id"]})
    if result.get("suspend_registration"):
        lines.append("注意：该老人存在未处理预警，已暂停自动报名。")
    return "\n".join(lines)


def _fmt_action(result: Dict[str, Any]) -> str:
    if not result:
        return ""
    if result.get("success"):
        return (f"【操作成功】{result['action']} 已完成"
                f"（操作人 {result['operator_id']}，时间 {result['operated_at']}，"
                f"原因：{result['reason']}）")
    return f"【操作未执行】{result.get('message', '')}"


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    sources: List[Source] = []
    buttons: List[Dict[str, str]] = []
    blocks: List[str] = []

    # 1) 权限拒绝优先返回
    if not state.get("permission_ok"):
        block = AnswerBlock(
            text=f"无法完成该请求：{state.get('permission_reason', '权限不足')}",
            need_human=False,
        )
        return _finalize(state, block)

    # 2) 按已产生的中间结果拼装
    if state.get("knowledge_result"):
        blocks.append(_fmt_knowledge(state["knowledge_result"], sources))
    if state.get("health_result"):
        blocks.append(_fmt_health(state["health_result"]))
    if state.get("alert_result"):
        blocks.append(_fmt_alert(state["alert_result"]))
    if state.get("activity_result"):
        can_register = scope_of(state).has(Capability.ACTIVITY_REGISTER)
        blocks.append(_fmt_activity(state["activity_result"], buttons, can_register))
    if state.get("action_result"):
        blocks.append(_fmt_action(state["action_result"]))

    if not blocks:
        if state.get("errors"):
            blocks.append("处理过程中出现异常，已转人工协助，请稍后重试或联系护理主管。")
        elif state.get("intent_unknown"):
            blocks.append("抱歉，暂时没理解您的具体问题，已转人工协助确认。")
        else:
            blocks.append("抱歉，暂时无法理解该问题，已转人工协助。")

    # 写操作已完成时不再下发报名按钮，避免重复操作与文案矛盾
    if (state.get("action_result") or {}).get("success"):
        buttons.clear()

    # 3) 人工确认提示放在最后，保证用户一定看到
    ticket = state.get("review_ticket") or {}
    human_note = ""
    if ticket:
        assignee = ROLE_LABELS.get(ticket.get("assignee_role"), "护理师")
        human_note = (
            f"\n已转人工确认（工单 {ticket.get('ticket_id')}）：{ticket.get('reason')}\n"
            f"请等待{assignee}处理，本结论不作为最终处置依据。"
        )
    elif state.get("need_human"):
        human_note = "\n该问题涉及人工判断，已提交护理师复核。"

    data_as_of = (state.get("health_result") or {}).get("data_as_of")

    # 有模型生成结果时优先采用，人工提示仍保留；否则用模板拼装
    llm_answer = state.get("llm_answer")
    if llm_answer:
        text = llm_answer + (human_note or "")
    else:
        text = "\n\n".join(blocks) + (human_note or "")

    block = AnswerBlock(
        text=text,
        sources=sources,
        data_as_of=data_as_of,
        buttons=buttons,
        need_human=bool(state.get("need_human")),
        review_ticket_id=ticket.get("ticket_id"),
    )
    return _finalize(state, block)


def _finalize(state: Dict[str, Any], block: AnswerBlock) -> Dict[str, Any]:
    audit_logger.log(
        trace_id=state.get("trace_id", ""), actor_id=scope_of(state).actor_id,
        role=scope_of(state).role, stage="response_formatter", action="answer",
        params={"need_human": block.need_human,
                "sources": len(block.sources)},
        result_digest=digest(block.text),
        elder_id=state.get("elder_id"),
        human_intervention=block.need_human,
    )
    return {
        "answer": block.to_dict(),
        "visited": list(state.get("visited", [])) + ["response_formatter"],
    }
