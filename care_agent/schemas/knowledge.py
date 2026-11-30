"""接口 2：护理知识检索接口。

PDF 要求返回结果必须包含四件事：
答案片段 / 来源文档 / 适用场景 / 是否需要人工确认。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from .common import Source


@dataclass
class KnowledgeQuery:
    query: str
    top_k: int = 5
    # PDF 示例：["跌倒处置", "应急预案", "护理SOP"]
    filters: List[str] = field(default_factory=list)
    elder_id: Optional[str] = None   # 可选：结合老人风险标签做场景化召回

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class KnowledgeChunk:
    text: str
    source: Source
    applicable_scene: str = ""      # 适用场景
    need_human: bool = False        # 该片段本身是否标注需人工确认

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "source": self.source.to_dict(),
            "applicable_scene": self.applicable_scene,
            "need_human": self.need_human,
        }


@dataclass
class KnowledgeResponse:
    chunks: List[KnowledgeChunk] = field(default_factory=list)
    need_human: bool = False
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunks": [c.to_dict() for c in self.chunks],
            "need_human": self.need_human,
            "message": self.message,
        }
