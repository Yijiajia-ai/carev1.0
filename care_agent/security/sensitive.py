"""敏感结论识别与转人工判定。

PDF 明确五类敏感操作不能由智能体单独决定：
护理等级变更 / 用药调整 / 家属重大通知 / 送医建议 / 活动适老判定。

这里的做法是"双保险"：
1) 关键词 + 显式声明识别（本文件）；
2) 工具层执行前再校验一次（tools/activity_api.py 等）。
只要任一环节命中，就走 human_review 节点，产出待确认工单。
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from ..schemas.common import SensitiveAction

# 关键词 → 敏感动作。生产环境建议换成分类模型，这里是可解释的兜底规则。
_KEYWORD_RULES: List[Tuple[SensitiveAction, List[str]]] = [
    (SensitiveAction.CARE_LEVEL_CHANGE, [
        "护理等级", "升级照护", "降级", "变更等级", "改等级", "调整照护级别",
    ]),
    (SensitiveAction.MEDICATION_ADJUST, [
        "加药", "减药", "停药", "改药量", "调整用药", "换药", "用药剂量",
    ]),
    (SensitiveAction.HOSPITAL_REFERRAL, [
        "要不要送医", "送医院", "转诊", "急诊", "需要就医", "该不该去医院",
    ]),
    (SensitiveAction.FAMILY_NOTIFICATION, [
        "通知家属", "告知家属", "联系子女", "重大情况", "病情告知",
    ]),
    (SensitiveAction.ACTIVITY_FITNESS_JUDGEMENT, [
        "能不能参加", "可以参加吗", "适不适合", "适合参加", "能否外出",
        "能不能外出", "适老判定",
    ]),
]

# 医疗判断类问法：即使没有命中上面五类，也不直接给结论
_MEDICAL_HINT = re.compile(r"(诊断|是不是得了|病情|吃什么药|怎么治疗|输液|处方)")

# 适老判定的句式变体："能不能参加""适合外出吗""可以参加吗"
# 用正则兜住口语变形，纯关键词表会漏掉"能参加""可以去吗"这类说法
_FITNESS_PATTERN = re.compile(
    r"(能不能|能否|可不可以|可以|适合|合不合适|能).{0,4}(参加|外出|出门|报名参加)"
)


def detect_sensitive_action(text: str) -> Optional[SensitiveAction]:
    """从用户提问里识别敏感动作。返回第一个命中的动作。"""
    if not text:
        return None

    # 先跑一次句式匹配，覆盖"能参加下午的手工课吗"这类口语
    if _FITNESS_PATTERN.search(text):
        return SensitiveAction.ACTIVITY_FITNESS_JUDGEMENT

    for action, keywords in _KEYWORD_RULES:
        for kw in keywords:
            if kw in text:
                return action
    return None


def is_medical_judgement(text: str) -> bool:
    return bool(_MEDICAL_HINT.search(text or ""))


def requires_human_review(text: str,
                          sensitive: Optional[SensitiveAction] = None
                          ) -> Tuple[bool, Optional[SensitiveAction], str]:
    """综合判定是否需要人工复核，返回 (需要, 动作, 原因)。"""
    action = sensitive or detect_sensitive_action(text)
    if action:
        return True, action, f"命中敏感操作：{action.value}"
    if is_medical_judgement(text):
        return True, None, "涉及医疗判断，不由智能体单独结论"
    return False, None, ""


def human_review_reason(action: Optional[SensitiveAction]) -> str:
    """给工单用的可读原因。"""
    mapping = {
        SensitiveAction.CARE_LEVEL_CHANGE: "护理等级变更需护理主管确认",
        SensitiveAction.MEDICATION_ADJUST: "用药调整需医护确认",
        SensitiveAction.FAMILY_NOTIFICATION: "家属重大通知需负责人审核后发送",
        SensitiveAction.HOSPITAL_REFERRAL: "送医建议需医护判断",
        SensitiveAction.ACTIVITY_FITNESS_JUDGEMENT: "活动适老判定需护理师确认行动能力",
    }
    if action is None:
        return "涉及医疗判断，转人工复核"
    return mapping.get(action, "敏感结论转人工")
