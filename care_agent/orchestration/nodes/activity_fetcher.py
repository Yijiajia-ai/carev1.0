"""节点 6：activity_fetcher —— 查询活动。

对应子智能体「日常活动查询」。
返回：活动名称 / 时间 / 地点 / 名额 / 报名状态 / 适老提示。

前置联动：如果上游 alert_evaluator 已标记 suspend_registration，
这里给所有活动打上"暂停自动报名"标记 —— 这是 PDF
「异常预警 + 活动查询」联动的落点。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Intent
from ...tools import tool_registry
from ..router import extract_activity_id
from .base import ctx_of, mark_done


def _parse_filters(query: str) -> Dict[str, str]:
    """从自然语言里抽活动筛选条件。生产可换成 LLM 结构化抽取。"""
    import re

    date = ""
    m = re.search(r"(2026-\d{2}-\d{2})", query)
    if m:
        date = m.group(1)
    elif "今天" in query:
        date = "2026-10-27"      # demo 用固定"今天"，生产注入系统时间

    building = ""
    b = re.search(r"([AB])栋", query)
    if b:
        building = f"{b.group(1)}栋"

    activity_type = ""
    for kw in ("手工课", "康复操", "书法", "生日会", "合唱", "园艺"):
        if kw in query:
            activity_type = kw
            break

    period = ""
    if "上午" in query or "早上" in query:
        period = "morning"
    elif "下午" in query:
        period = "afternoon"
    elif "晚上" in query:
        period = "evening"

    return {"date": date, "building": building,
            "activity_type": activity_type, "period": period}


def _in_period(start_time: str, period: str) -> bool:
    if not period:
        return True
    try:
        hour = int(start_time.split(":")[0])
    except (ValueError, IndexError):
        return True
    if period == "morning":
        return hour < 12
    if period == "afternoon":
        return 12 <= hour < 18
    return hour >= 18


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    query = state.get("query", "")
    filters = _parse_filters(query)
    # 写操作场景下，活动 id 来自问句，需要精确匹配
    activity_id = extract_activity_id(query)

    resp = tool_registry.invoke(
        "query_activities", ctx_of(state),
        date=filters["date"], building=filters["building"],
        activity_type=filters["activity_type"],
        elder_id=state.get("elder_id"),
    )
    payload = resp.to_dict()
    # 时段过滤：口语里的"下午"必须落到 12:00 之后的活动
    if filters["period"]:
        payload["activities"] = [
            a for a in payload["activities"]
            if _in_period(a["start_time"], filters["period"])
        ]
        if not payload["activities"]:
            payload["message"] = "该时段暂无活动"

    # 精准指定活动时，把规则一起带回来（供"能不能参加"类问题使用）
    if activity_id:
        rules = tool_registry.invoke("query_activity_rules", ctx_of(state),
                                     activity_id=activity_id)
        payload["selected_activity"] = rules
    elif len(payload.get("activities", [])) == 1:
        # 只命中一个活动时默认选中它，让"帮我报名下午的手工课"这类口语能落到具体活动
        only = payload["activities"][0]
        payload["selected_activity"] = {
            "found": True,
            "activity_id": only["activity_id"],
            "name": only["name"],
            "intensity": only["intensity"],
            "elder_hint": only["elder_hint"],
        }

    payload["suspend_registration"] = state.get("suspend_registration", False)
    update: Dict[str, Any] = {
        "activity_result": payload,
        "visited": list(state.get("visited", [])) + ["activity_fetcher"],
    }
    update.update(mark_done(state, Intent.ACTIVITY_QUERY.value))
    return update
