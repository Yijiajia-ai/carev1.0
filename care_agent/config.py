"""全局配置：预警阈值 / 通知渠道 / 向量检索 / 模型 / 特性开关 / JWT 鉴权。

所有可切换项集中在 settings 单例，业务模块只依赖 settings，
不在各处直接读环境变量。JWT 用标准库实现，无需额外依赖。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict

_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class AlertConfig:
    bp_consecutive_times: int = 3
    bp_systolic_high: int = 160
    hr_high: int = 120
    hr_low: int = 50
    night_wandering_count: int = 3
    medication_skip_days: int = 2
    window_hours: int = 24


@dataclass
class NotifyConfig:
    dry_run: bool = True
    wecom_webhook: str = ""
    miniprogram_template_id: str = ""
    sms_enabled: bool = False


@dataclass
class VectorConfig:
    top_k: int = 4
    embedding_model: str = "all-MiniLM-L6-v2"
    score_threshold: float = 0.0


@dataclass
class LLMConfig:
    provider: str = field(
        default_factory=lambda: os.getenv("CARE_LLM_PROVIDER", "openai_compatible")
    )
    base_url: str = field(
        default_factory=lambda: os.getenv(
            "CARE_LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
    )
    api_key: str = field(default_factory=lambda: os.getenv("CARE_LLM_API_KEY", "sk-ws-H.XDXRMDX.BWuf.MEQCIFEcRs2gI0ZSTf4d5H-DvFk55KXIYZx_7hU5rGvQSciTAiBsPptKJYjzGXpy3fW6u0qyQn9YuuF6Pu1JT5y2XV4uVw"))
    model: str = field(default_factory=lambda: os.getenv("CARE_LLM_MODEL", "qwen-plus"))
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class RAGConfig:
    enabled: bool = field(
        default_factory=lambda: os.getenv("CARE_RAG_ENABLED", "1") == "1"
    )
    api_base: str = field(
        default_factory=lambda: os.getenv(
            "CARE_RAG_API_BASE", "http://127.0.0.1:8010/api/v1"
        )
    )
    timeout: int = field(default_factory=lambda: int(os.getenv("CARE_RAG_TIMEOUT", "60")))


@dataclass
class OrchestrationConfig:
    max_steps: int = 20


@dataclass
class AuthConfig:
    jwt_secret: str = field(
        default_factory=lambda: os.getenv("CARE_JWT_SECRET", "care-agent-dev-secret-change-me")
    )
    jwt_algorithm: str = "HS256"
    jwt_expire_seconds: int = 8 * 3600
    jwt_issuer: str = "care-agent"


feature_flags: Dict[str, bool] = {
    "knowledge_qa": True,
    "activity_query": True,
    "health_query": True,
    "alert_handoff": True,
    "activity_register": True,
    "family_digest": True,
    "iot_binding": False,
    "activity_elder_hint": True,
    "multi_agent_loop": False,
}


class Settings:
    def __init__(self) -> None:
        self.alert = AlertConfig()
        self.notify = NotifyConfig()
        self.vector = VectorConfig()
        self.llm = LLMConfig()
        self.rag = RAGConfig()
        self.orchestration = OrchestrationConfig()
        self.auth = AuthConfig()
        self.audit_log_path = os.getenv(
            "CARE_AUDIT_LOG", str(_ROOT / "runtime" / "audit.jsonl")
        )

    def enabled(self, name: str) -> bool:
        return bool(feature_flags.get(name, False))


settings = Settings()

__all__ = [
    "settings", "feature_flags", "Settings",
    "AlertConfig", "NotifyConfig", "VectorConfig",
    "LLMConfig", "RAGConfig", "OrchestrationConfig", "AuthConfig",
]
