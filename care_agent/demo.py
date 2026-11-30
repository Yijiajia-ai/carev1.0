"""端到端演示：跑通五层架构与四组联动场景。

    python -m care_agent.demo

不依赖任何外部服务，全部走 mock 数据。
"""

from __future__ import annotations

from typing import Any, Dict

from .channels import gateway
from .channels.base import InboundMessage
from .schemas.common import Role
from .security.audit import audit_logger
from .subagents import agent_registry
from .tools import tool_registry

BAR = "=" * 78


def show(title: str, msg: InboundMessage) -> Dict[str, Any]:
    out = gateway.handle(msg)
    print(BAR)
    print(f"[{title}]")
    print(f"问：{msg.text}    （渠道 {msg.channel} / 角色 {msg.role.value}）")
    print(f"链路：{' → '.join(out.get('trace', []))}")
    print("-" * 78)
    print(out.get("text", ""))
    if out.get("buttons"):
        print(f"\n按钮：{[b['text'] for b in out['buttons']]}")
    print()
    return out


def main() -> None:
    print("\n" + BAR)
    print("养老智能体 v1.0 · 五层架构演示")
    print(BAR)
    print("已注册子智能体：")
    for a in agent_registry.describe():
        print(f"  · {a['name']}  意图={a['intents']}  工具={len(a['tools'])} 个")
    print(f"已注册工具：{len(tool_registry.list_names())} 个")
    print()

    # 1. 护理知识问答（第一阶段）
    show("场景1 护理知识问答 · 企微", InboundMessage(
        channel="wecom", user_id="CG1001", role=Role.CAREGIVER,
        text="老人夜间跌倒后怎么处理", elder_id="E20261027001"))

    # 2. 日常活动查询（家属端，第一阶段）
    show("场景2 家属查活动 · 小程序", InboundMessage(
        channel="family_mp", user_id="F001", role=Role.FAMILY,
        text="李奶奶下午有什么活动", elder_id="E20261027001"))

    # 3. 健康数据查询（护理师，第一阶段）
    show("场景3 健康数据查询 · 机构后台", InboundMessage(
        channel="backend", user_id="CG1001", role=Role.CAREGIVER,
        text="李奶奶最近血压和睡眠怎么样", elder_id="E20261027001"))

    # 4. 异常预警 + 活动联动（第二阶段）：预警触发后暂停自动报名
    show("场景4 健康+预警+活动联动 · 机构后台", InboundMessage(
        channel="backend", user_id="CG1001", role=Role.CAREGIVER,
        text="李奶奶今天适合外出活动吗", elder_id="E20261027001"))

    # 5. 活动报名（第二阶段，写操作留痕）
    show("场景5 活动报名 · 企微", InboundMessage(
        channel="wecom", user_id="CG1001", role=Role.CAREGIVER,
        text="帮我报名 ACT20261027003 书法班，家属要求", elder_id="E20261027001"))

    # 6. 活动签到 + 回流健康档案
    show("场景6 活动签到回流档案 · 企微", InboundMessage(
        channel="wecom", user_id="CG1001", role=Role.CAREGIVER,
        text="李奶奶到书法班了，签到 ACT20261027003", elder_id="E20261027001"))

    # 7. 敏感操作：适老判定 → 转人工
    show("场景7 敏感操作转人工 · 家属小程序", InboundMessage(
        channel="family_mp", user_id="F001", role=Role.FAMILY,
        text="李奶奶能参加下午的手工课吗", elder_id="E20261027001"))

    # 8. 越权访问 → 拒绝
    show("场景8 越权访问被拒 · 家属小程序", InboundMessage(
        channel="family_mp", user_id="F001", role=Role.FAMILY,
        text="王爷爷最近血压怎么样", elder_id="E20261027002"))

    # 9. 老人端本人活动（老人端为后期扩展，此处验证适配位可用）
    show("场景9 老人端本人活动 · 床头屏", InboundMessage(
        channel="bedhead", user_id="E20261027001", role=Role.ELDER,
        text="我今天下午有什么活动", elder_id="E20261027001"))

    # 审计留痕
    records = audit_logger.query(limit=10000)
    print(BAR)
    print(f"审计日志：累计 {audit_logger.count()} 条，最近 5 条：")
    for r in records[-5:]:
        print(f"  {r['created_at']} | {r['stage']:<18} | {r['action']:<16} "
              f"| role={r['role']:<10} | human={r['human_intervention']}")
    print(f"其中人工干预：{len(audit_logger.human_interventions())} 条")
    print(BAR)


if __name__ == "__main__":
    main()
