"""用户仓储：封装 SQLite 三张表，供认证与权限层调用。

延续现有「抽象基类 + 实现 + 全局单例注册」的分层风格。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import sqlite_db


@dataclass
class UserRecord:
    user_id: str
    username: str
    role: str
    display_name: str
    areas: List[str] = field(default_factory=list)
    active: bool = True

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UserRecord":
        return cls(
            user_id=data["user_id"],
            username=data["username"],
            role=data["role"],
            display_name=data.get("display_name", ""),
            areas=list(data.get("areas") or []),
            active=bool(data.get("active", True)),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "role": self.role,
            "display_name": self.display_name,
            "areas": self.areas,
        }


class UserRepository(ABC):
    @abstractmethod
    def get_by_username(self, username: str) -> Optional[UserRecord]: ...

    @abstractmethod
    def get(self, user_id: str) -> Optional[UserRecord]: ...

    @abstractmethod
    def verify(self, username: str, password: str) -> Optional[UserRecord]: ...

    @abstractmethod
    def bound_elder_ids(self, user_id: str) -> List[str]: ...


class SqliteUserRepository(UserRepository):
    def get_by_username(self, username: str) -> Optional[UserRecord]:
        data = sqlite_db.get_user_by_username(username)
        return UserRecord.from_dict(data) if data else None

    def get(self, user_id: str) -> Optional[UserRecord]:
        data = sqlite_db.get_user(user_id)
        return UserRecord.from_dict(data) if data else None

    def verify(self, username: str, password: str) -> Optional[UserRecord]:
        data = sqlite_db.verify_user(username, password)
        return UserRecord.from_dict(data) if data else None

    def bound_elder_ids(self, user_id: str) -> List[str]:
        return sqlite_db.bound_elder_ids(user_id)
