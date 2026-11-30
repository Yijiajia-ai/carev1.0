"""意图识别。

两级策略，与 PDF「意图识别：是护理知识、健康数据、异常预警，还是活动查询」对应：
1. 规则优先：关键词 + 实体信号，快、可解释、零成本，覆盖 80% 的养老场景问法；
2. LLM 兜底：规则置信度不足时调模型做分类。

为什么规则优先：护理场景的提问句式高度集中（"怎么处理""血压多少""有什么活动"），
规则既准又稳；把 LLM 放在兜底位可以显著降低成本与不确定性。

多意图：一次提问可能同时涉及活动 + 健康（"李奶奶今天适合外出活动吗"），
因此输出的是**有序意图队列**，不是单一标签。
"""

from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

from ..schemas.common import Intent

# 关键词表：按"越具体越靠前"排列，命中即累积
_KEYWORDS: List[Tuple[Intent, List[str]]] = [
    (Intent.ACTION, [
        "报名", "取消报名", "帮我报", "签到", "取报名", "退报名",
    ]),
    (Intent.ALERT_EVAL, [
        "预警", "报警", "异常吗", "有没有异常", "风险提示", "离床", "跌倒预警",
        "血压有没有问题", "需要关注吗",
    ]),
    (Intent.HEALTH_QUERY, [
        "血压", "心率", "血糖", "睡眠", "用药", "体温", "体征",
        "健康数据", "最近身体", "指标", "怎么样", "近况",
        "身体情况", "情况如何", "状况",
    ]),
    (Intent.ACTIVITY_QUERY, [
        "活动", "手工课", "康复操", "书法", "课程", "安排", "有什么可以参加",
        "外出", "参加",
    ]),
    (Intent.KNOWLEDGE_QA, [
        "怎么处理", "怎么办", "如何", "流程", "sop", "预案", "规范",
        "注意事项", "照护要点", "培训", "有什么要求", "制度",
        "日常护理", "护理要注意", "照护", "怎么护理", "护理要点",
    ]),
]

# 活动 + 体质判断类问法，需要同时查活动和健康（PDF 联动场景）
_CROSS_HEALTH_ACTIVITY = re.compile(
    r"(适合|能不能|可以).{0,6}(活动|外出|参加)"
)


def rule_based(query: str) -> Tuple[List[Intent], float]:
    """返回 (意图队列, 置信度)。队列按"事实 → 判断"顺序排列。"""
    q = (query or "").lower()
    hits: List[Intent] = []

    for intent, kws in _KEYWORDS:
        if any(k in q for k in kws):
            hits.append(intent)

    # "适合外出活动吗" 这类问法必须补上健康查询，否则无法给出风险提示
    if _CROSS_HEALTH_ACTIVITY.search(q) and Intent.HEALTH_QUERY not in hits:
        hits.append(Intent.HEALTH_QUERY)
    # 指标 + 护理/照护 → 知识库与数据双查：既给照护要点又给该老人事实
    if any(k in q for k in ("护理", "照护", "日常")) and any(
            k in q for k in ("血压", "心率", "血糖", "睡眠", "用药", "指标")):
        if Intent.KNOWLEDGE_QA not in hits:
            hits.append(Intent.KNOWLEDGE_QA)
        if Intent.HEALTH_QUERY not in hits:
            hits.append(Intent.HEALTH_QUERY)
    # "能参加手工课吗" 还需要活动规则（知识库）
    if re.search(r"(能|可以|适合).{0,4}(参加|报)", q) and Intent.KNOWLEDGE_QA not in hits:
        hits.append(Intent.KNOWLEDGE_QA)
    # 泛化状态问法（怎么样/近况等）：知识库照护要点 + 该老人健康数据双查
    if any(k in q for k in ("怎么样", "近况", "情况如何", "状况", "还好吗", "今天如何")):
        if Intent.KNOWLEDGE_QA not in hits:
            hits.append(Intent.KNOWLEDGE_QA)
        if Intent.HEALTH_QUERY not in hits:
            hits.append(Intent.HEALTH_QUERY)

    if not hits:
        return [], 0.0

    ordered = _order(hits)
    # 命中意图越多，多意图并存的概率越高；只命中一个时给较高置信度
    confidence = 0.9 if len(ordered) == 1 else 0.75
    return ordered, confidence


def llm_based(query: str) -> Tuple[List[Intent], float]:
    """模型兜底分类：收到用户问题后、任务分发前，默认调用本地 LoRA 意图模型。

    规则识别未命中时才进入这里。LoRA 输出 7 类中文标签，映射为编排层 Intent。
    可用 CARE_INTENT_LORA_DISABLED=1 关闭模型，回到原有 LLM 适配位。
    """
    if os.getenv("CARE_INTENT_LORA_DISABLED") != "1":
        from .lora_intent import classify
        intents = classify(query)
        if intents:
            return intents, 0.85

    from ..config import settings
    if settings.llm.provider == "mock" or not settings.llm.api_key:
        return [], 0.0
    # TODO(生产): 按 config.llm.provider 调百炼/DeepSeek/OpenAI，JSON mode 输出意图队列
    return [], 0.0


def _order(intents: List[Intent]) -> List[Intent]:
    """固定顺序：先取事实（知识/健康/预警），再取业务对象（活动），最后写操作。

    这个顺序让 response_formatter 拿到的上下文天然是"结论所需的前置信息"，
    也让联动场景不需要额外编排逻辑。
    """
    priority = [
        Intent.KNOWLEDGE_QA,
        Intent.HEALTH_QUERY,
        Intent.ALERT_EVAL,
        Intent.ACTIVITY_QUERY,
        Intent.ACTION,
    ]
    uniq = list(dict.fromkeys(intents))
    return sorted(uniq, key=lambda i: priority.index(i) if i in priority else 99)


class IntentRouter:
    """对外的意图识别门面。"""

    def __init__(self, threshold: float = 0.5):
        self.threshold = threshold

    def route(self, query: str) -> Tuple[List[Intent], float, str]:
        """返回 (意图队列, 置信度, 识别方式)。"""
        intents, conf = rule_based(query)
        if conf >= self.threshold and intents:
            return intents, conf, "rule"
        intents2, conf2 = llm_based(query)
        if intents2:
            return _order(intents2), conf2, "llm"
        if intents:
            return intents, conf, "rule_low"
        return [Intent.UNKNOWN], 0.0, "fallback"


intent_router = IntentRouter()


def extract_elder_id(query: str) -> Optional[str]:
    """从问句里抽 elder_id（示例：E20261027001）。"""
    m = re.search(r"[Ee]\d{11}", query or "")
    return m.group(0).upper() if m else None


def extract_activity_id(query: str) -> Optional[str]:
    m = re.search(r"ACT\d{11}", query or "", re.IGNORECASE)
    return m.group(0).upper() if m else None


def extract_action_kind(query: str) -> str:
    """识别写操作类型：报名 / 取消 / 签到。"""
    q = query or ""
    if "取消" in q or "退报" in q:
        return "cancel"
    if "签到" in q:
        return "checkin"
    return "register"
