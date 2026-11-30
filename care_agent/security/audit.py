"""审计日志。

PDF 要求：保留提问、调用工具、返回结果、人工干预记录。
落地形态是 JSONL：一行一条，便于后续接 ELK / ClickHouse 做检索与合规审计。

注意：审计是旁路，任何异常都不能阻断主流程。
"""

from __future__ import annotations

import json
import os
import threading
from collections import deque
from typing import Any, Deque, Dict, List, Optional

from ..config import settings
from ..schemas.common import AuditRecord, Role, now_iso


class AuditLogger:
    """线程安全的内存 + 文件双写审计器。"""

    def __init__(self, path: Optional[str] = None, max_memory: int = 2000):
        self.path = path if path is not None else settings.audit_log_path
        self._buffer: Deque[Dict[str, Any]] = deque(maxlen=max_memory)
        self._lock = threading.Lock()

    def log(self, trace_id: str, actor_id: str, role: Role, stage: str,
            action: str, tool: Optional[str] = None,
            params: Optional[Dict[str, Any]] = None,
            result_digest: str = "", elder_id: Optional[str] = None,
            human_intervention: bool = False) -> AuditRecord:
        record = AuditRecord(
            trace_id=trace_id,
            actor_id=actor_id,
            role=role,
            stage=stage,
            action=action,
            tool=tool,
            params=_sanitize(params or {}),
            result_digest=result_digest,
            elder_id=elder_id,
            human_intervention=human_intervention,
        )
        self._append(record.to_dict())
        return record

    def _append(self, row: Dict[str, Any]) -> None:
        with self._lock:
            self._buffer.append(row)
            if not self.path:
                return
            try:
                os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except OSError:
                # 审计写盘失败不能影响业务，只在内存留痕
                pass

    def query(self, trace_id: Optional[str] = None,
              elder_id: Optional[str] = None,
              limit: int = 100) -> List[Dict[str, Any]]:
        rows = list(self._buffer)
        if trace_id:
            rows = [r for r in rows if r["trace_id"] == trace_id]
        if elder_id:
            rows = [r for r in rows if r.get("elder_id") == elder_id]
        return rows[-limit:]

    def human_interventions(self, limit: int = 50) -> List[Dict[str, Any]]:
        return [r for r in self._buffer if r.get("human_intervention")][-limit:]

    def count(self) -> int:
        """当前内存中保留的审计条数（缓冲区有上限，仅作观测用）。"""
        return len(self._buffer)


# 敏感字段不落盘
_SENSITIVE_KEYS = {"id_card", "phone", "password", "token", "api_key"}


def _sanitize(params: Dict[str, Any]) -> Dict[str, Any]:
    return {k: ("***" if k in _SENSITIVE_KEYS else v) for k, v in params.items()}


def digest(obj: Any, max_len: int = 120) -> str:
    """把任意返回值压成一行摘要，避免审计日志被大对象撑爆。"""
    try:
        s = json.dumps(obj, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        s = str(obj)
    return s[:max_len]


audit_logger = AuditLogger()
