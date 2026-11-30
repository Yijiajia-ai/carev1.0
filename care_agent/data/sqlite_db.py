"""SQLite 业务库：用户表 / 老人信息表 / 用户-老人关系表。

首次访问自动建表并写入演示数据。数据库文件默认 care_agent/data/care.db，
可用环境变量 CARE_DB_PATH 覆盖。仅用标准库 sqlite3，零新增依赖。

三张表：
  users        用户（登录名、密码哈希、角色、负责区域）
  elders       老人信息
  user_elder   用户-老人访问关系（权限判定的落点）
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import mock_db

DB_PATH = Path(
    os.getenv("CARE_DB_PATH", str(Path(__file__).resolve().parent / "care.db"))
)
_LOCK = threading.RLock()
_CONN: Optional[sqlite3.Connection] = None

_PBKDF2_ROUNDS = 120_000


# ---------------------------------------------------------------------------
# 密码哈希：PBKDF2-HMAC-SHA256（标准库实现，格式 pbkdf2_sha256$salt$digest）
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), _PBKDF2_ROUNDS
    )
    return f"pbkdf2_sha256${salt}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, salt, digest = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), _PBKDF2_ROUNDS
        )
        return hmac.compare_digest(candidate.hex(), digest)
    except Exception:
        return False


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    global _CONN
    if _CONN is None:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CONN = sqlite3.connect(str(DB_PATH), check_same_thread=False)
        _CONN.row_factory = sqlite3.Row
        _init_schema(_CONN)
        _seed(_CONN)
    return _CONN


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id       TEXT PRIMARY KEY,
            username      TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role          TEXT NOT NULL,
            display_name  TEXT NOT NULL,
            areas         TEXT NOT NULL DEFAULT '[]',
            active        INTEGER NOT NULL DEFAULT 1,
            created_at    TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS elders (
            elder_id   TEXT PRIMARY KEY,
            name       TEXT NOT NULL,
            age        INTEGER,
            room       TEXT,
            building   TEXT,
            care_level TEXT,
            risk_tags  TEXT NOT NULL DEFAULT '[]',
            notes      TEXT
        );
        CREATE TABLE IF NOT EXISTS user_elder (
            user_id  TEXT NOT NULL,
            elder_id TEXT NOT NULL,
            relation TEXT NOT NULL DEFAULT '绑定',
            PRIMARY KEY (user_id, elder_id)
        );
        CREATE INDEX IF NOT EXISTS idx_user_elder_user ON user_elder(user_id);
        CREATE INDEX IF NOT EXISTS idx_user_elder_elder ON user_elder(elder_id);
        """
    )
    conn.commit()


def _seed(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return

    for elder in mock_db.ELDERS:
        conn.execute(
            "INSERT OR IGNORE INTO elders "
            "(elder_id,name,age,room,building,care_level,risk_tags,notes) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                elder["elder_id"], elder["name"], elder.get("age"),
                elder.get("room"), elder.get("building"), elder.get("care_level"),
                json.dumps(elder.get("risk_tags", []), ensure_ascii=False),
                elder.get("notes", ""),
            ),
        )

    # 初始密码统一 123456，管理员 admin123；生产必须通过环境变量/初始化脚本重置
    users = [
        ("AD9001", "admin", "admin123", "admin", "系统管理员", ["*"]),
        ("CG1001", "liu", "123456", "caregiver", "小刘（护理师）", ["A栋"]),
        ("CG1002", "chen", "123456", "caregiver", "小陈（护理师）", ["A栋", "B栋"]),
        ("OP2001", "zhao", "123456", "operator", "小赵（运营）", ["A栋", "B栋"]),
        ("F001", "family1", "123456", "family", "李奶奶家属", []),
        ("F002", "family2", "123456", "family", "李奶奶家属2", []),
        ("F003", "family3", "123456", "family", "王爷爷家属", []),
        ("E20261027001", "elder1", "123456", "elder", "李奶奶（老人端）", []),
    ]
    for user_id, username, pwd, role, name, areas in users:
        conn.execute(
            "INSERT INTO users "
            "(user_id,username,password_hash,role,display_name,areas,active,created_at) "
            "VALUES (?,?,?,?,?,?,1,?)",
            (
                user_id, username, hash_password(pwd), role, name,
                json.dumps(areas, ensure_ascii=False), _now(),
            ),
        )

    bindings = [
        ("CG1001", "E20261027001", "责任护理"),
        ("CG1001", "E20261027002", "责任护理"),
        ("CG1002", "E20261027002", "责任护理"),
        ("CG1002", "E20261027003", "责任护理"),
        ("F001", "E20261027001", "家属"),
        ("F002", "E20261027001", "家属"),
        ("F003", "E20261027002", "家属"),
        ("E20261027001", "E20261027001", "本人"),
    ]
    conn.executemany(
        "INSERT INTO user_elder (user_id,elder_id,relation) VALUES (?,?,?)", bindings
    )
    conn.commit()


# ---------------------------------------------------------------------------
# 查询接口
# ---------------------------------------------------------------------------
def _user_dict(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    data["areas"] = json.loads(data["areas"]) if isinstance(data["areas"], str) else data["areas"]
    data["active"] = bool(data["active"])
    data.pop("password_hash", None)
    return data


def _elder_dict(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    data["risk_tags"] = (
        json.loads(data["risk_tags"]) if isinstance(data["risk_tags"], str) else data["risk_tags"]
    )
    return data


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        row = _connect().execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        return _user_dict(row) if row else None


def get_user(user_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        row = _connect().execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return _user_dict(row) if row else None


def verify_user(username: str, password: str) -> Optional[Dict[str, Any]]:
    """校验用户名密码，成功返回用户（不含哈希），失败返回 None。"""
    with _LOCK:
        row = _connect().execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
        if not row or not row["active"]:
            return None
        if not verify_password(password, row["password_hash"]):
            return None
        return _user_dict(row)


def bound_elder_ids(user_id: str) -> List[str]:
    with _LOCK:
        rows = _connect().execute(
            "SELECT elder_id FROM user_elder WHERE user_id = ?", (user_id,)
        ).fetchall()
        return [r["elder_id"] for r in rows]


def list_bindings() -> List[Dict[str, str]]:
    with _LOCK:
        rows = _connect().execute(
            "SELECT user_id,elder_id,relation FROM user_elder "
            "ORDER BY user_id,elder_id"
        ).fetchall()
        return [dict(r) for r in rows]


def get_elder(elder_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        row = _connect().execute(
            "SELECT * FROM elders WHERE elder_id = ?", (elder_id,)
        ).fetchone()
        return _elder_dict(row) if row else None


def list_elders() -> List[Dict[str, Any]]:
    with _LOCK:
        rows = _connect().execute("SELECT * FROM elders ORDER BY elder_id").fetchall()
        return [_elder_dict(r) for r in rows]


def list_accessible_elders(user: Dict[str, Any]) -> List[Dict[str, Any]]:
    """三表联查：按用户角色/区域/绑定关系返回可访问老人。"""
    role = user.get("role")
    if role == "admin":
        return list_elders()
    if role == "operator":
        areas = user.get("areas") or []
        return [e for e in list_elders() if "*" in areas or e["building"] in areas]
    if role == "elder":
        return [e for e in list_elders() if e["elder_id"] == user["user_id"]]

    with _LOCK:
        rows = _connect().execute(
            "SELECT e.* FROM elders e JOIN user_elder b ON e.elder_id = b.elder_id "
            "WHERE b.user_id = ? ORDER BY e.elder_id",
            (user["user_id"],),
        ).fetchall()
        return [_elder_dict(r) for r in rows]
