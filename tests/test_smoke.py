"""骨架冒烟测试：验证五层的关键契约，不依赖任何外部服务。

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import unittest

from care_agent.channels import gateway
from care_agent.channels.base import InboundMessage
from care_agent.knowledge import knowledge_base
from care_agent.orchestration import decide_next, new_state, orchestrator
from care_agent.schemas.common import Capability, Role
from care_agent.security import build_scope
from care_agent.security.sensitive import detect_sensitive_action
from care_agent.schemas.common import SensitiveAction
from care_agent.tools import tool_registry
from care_agent.tools.base import ToolContext, ToolPermissionError

ELDER = "E20261027001"


def ask(query: str, actor: str = "CG1001", role: Role = Role.CAREGIVER,
        elder_id: str | None = ELDER, channel: str = "backend") -> dict:
    return gateway.handle(InboundMessage(
        channel=channel, user_id=actor, text=query,
        elder_id=elder_id, role=role))


class TestKnowledge(unittest.TestCase):
    def test_retrieve_fall_sop(self):
        hits = knowledge_base.retrieve("老人夜间跌倒后怎么处理", top_k=3,
                                       filters=["跌倒处置", "应急预案"])
        self.assertTrue(hits, "知识库应命中跌倒相关片段")
        self.assertIn("跌倒", hits[0][0].title)

    def test_source_carries_doc_type(self):
        hits = knowledge_base.retrieve("血压高怎么办", top_k=1)
        self.assertTrue(hits[0][0].doc_type)


class TestPermission(unittest.TestCase):
    def test_family_cannot_read_other_elder(self):
        out = ask("王爷爷最近血压怎么样", actor="F001", role=Role.FAMILY,
                  elder_id="E20261027002", channel="family_mp")
        self.assertIn("未获授权", out["text"])

    def test_operator_has_no_health_capability(self):
        scope = build_scope("OP2001", Role.OPERATOR)
        self.assertFalse(scope.has(Capability.HEALTH_READ))
        self.assertTrue(scope.has(Capability.ACTIVITY_STATS_READ))

    def test_tool_guard_blocks_without_capability(self):
        scope = build_scope("OP2001", Role.OPERATOR)
        ctx = ToolContext(trace_id="T-TEST", scope=scope, elder_id=ELDER)
        with self.assertRaises(ToolPermissionError):
            tool_registry.invoke("query_health", ctx, elder_id=ELDER)


class TestSensitive(unittest.TestCase):
    def test_detect_fitness_judgement(self):
        self.assertEqual(
            detect_sensitive_action("李奶奶能参加下午的手工课吗"),
            SensitiveAction.ACTIVITY_FITNESS_JUDGEMENT)
        self.assertEqual(
            detect_sensitive_action("李奶奶今天适合外出活动吗"),
            SensitiveAction.ACTIVITY_FITNESS_JUDGEMENT)

    def test_detect_medication(self):
        self.assertEqual(detect_sensitive_action("要不要给她加药"),
                         SensitiveAction.MEDICATION_ADJUST)

    def test_sensitive_query_creates_ticket(self):
        result = orchestrator.handle("李奶奶能参加下午的手工课吗",
                                     build_scope("F001", Role.FAMILY), ELDER)
        self.assertTrue(result["state"].get("human_review_done"))
        self.assertIsNotNone(result["answer"]["review_ticket_id"])


class TestAlert(unittest.TestCase):
    def test_bp_rule_triggers(self):
        result = orchestrator.handle("李奶奶有没有异常",
                                     build_scope("CG1001", Role.CAREGIVER), ELDER)
        alert = result["state"]["alert_result"]
        self.assertTrue(alert["triggered"])
        types = [a["alert_type"] for a in alert["alerts"]]
        self.assertIn("blood_pressure_high", types)
        self.assertTrue(alert["suspend_activity_registration"])
        self.assertFalse(any("diagnosis" in a for a in alert["alerts"]))


class TestWriteAction(unittest.TestCase):
    def test_action_requires_reason_and_operator(self):
        scope = build_scope("CG1001", Role.CAREGIVER)
        ctx = ToolContext(trace_id="T-TEST2", scope=scope, elder_id=ELDER)
        resp = tool_registry.invoke(
            "activity_action", ctx, elder_id=ELDER,
            activity_id="ACT20261027003", action="register",
            reason="", operator_id="CG1001", operator_role="caregiver")
        self.assertFalse(resp.success)
        self.assertIn("原因", resp.message)

    def test_checkin_writes_back_to_health(self):
        from care_agent.data import repos
        before = repos.health.query(ELDER, ["activity_participation"], "", "")
        ask("李奶奶到书法班了，签到 ACT20261027003")
        after = repos.health.query(ELDER, ["activity_participation"], "", "")
        self.assertGreater(len(after), len(before),
                           "签到后应回流一条活动参与记录")


class TestStateMachine(unittest.TestCase):
    def test_empty_state_routes_to_intent_router(self):
        state = new_state("T1", "随便问问", build_scope("CG1001", Role.CAREGIVER))
        self.assertEqual(decide_next(state), "intent_router")

    def test_trace_ends_with_formatter(self):
        result = orchestrator.handle("李奶奶最近血压怎么样",
                                     build_scope("CG1001", Role.CAREGIVER), ELDER)
        self.assertEqual(result["trace"][-1]["node"], "response_formatter")
        self.assertTrue(result["answer"]["text"])


class TestPrivacy(unittest.TestCase):
    def test_family_gets_hint_not_values(self):
        out = ask("李奶奶最近血压怎么样", actor="F001", role=Role.FAMILY,
                  channel="family_mp")
        self.assertIn("提示", out["text"])
        self.assertNotIn("168", out["text"])
        self.assertNotIn("blood_pressure", out["text"])


class TestHttpLayer(unittest.TestCase):
    """HTTP 层回归：重点是 openapi schema 能生成（否则 /docs 打不开）。

    模型若被写进 create_app() 函数内部，pydantic v2 无法解析 ForwardRef，
    /openapi.json 会 500，这里把该问题钉死。
    """

    def setUp(self):
        try:
            import fastapi  # noqa: F401
        except ImportError:
            self.skipTest("未安装 fastapi，跳过 HTTP 层测试")

    def test_openapi_schema_generates(self):
        from care_agent import create_app
        schema = create_app().openapi()
        for path in ("/v1", "/v1/ask", "/v1/elders/{elder_id}",
                     "/v1/activities/{activity_id}/actions"):
            self.assertIn(path, schema["paths"], f"缺少路由 {path}")

    def test_v1_is_navigation_not_business(self):
        """`/v1` 只做导航，不承载业务；业务在 `/v1/xxx` 下。"""
        from care_agent.api import create_app
        routes = {r.path for r in create_app().routes}
        self.assertIn("/v1", routes)
        self.assertIn("/v1/ask", routes)
        self.assertIn("/", routes)

    def test_invalid_role_returns_400(self):
        from care_agent.api import _parse_role
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _parse_role("boss")
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
