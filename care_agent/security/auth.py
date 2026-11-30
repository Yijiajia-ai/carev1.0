"""登录认证与 JWT 鉴权（HS256，标准库实现，无额外依赖）。

签发：login() → access_token（含 user_id/role/exp）
校验：user_from_token() → 校验签名与过期时间，并回查用户表确认账号仍有效
权限：可访问老人由 data/sqlite_db 的 users + elders + user_elder 三表联查得出
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, List, Optional

from ..config import settings
from ..data import sqlite_db


class TokenError(Exception):
    """令牌无效、过期、签名错误或用户已停用。"""


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def create_access_token(user: Dict[str, Any], expires_in: Optional[int] = None) -> str:
    """签发 JWT。payload 只放身份与角色，不放敏感信息。"""
    now = int(time.time())
    payload: Dict[str, Any] = {
        "sub": user["user_id"],
        "username": user["username"],
        "role": user["role"],
        "display_name": user.get("display_name", ""),
        "iat": now,
        "exp": now + int(expires_in or settings.auth.jwt_expire_seconds),
        "iss": settings.auth.jwt_issuer,
        "jti": secrets.token_hex(8),
    }
    header = {"alg": settings.auth.jwt_algorithm, "typ": "JWT"}
    signing_input = ".".join((
        _b64e(json.dumps(header, separators=(",", ":")).encode("utf-8")),
        _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
    ))
    signature = hmac.new(
        settings.auth.jwt_secret.encode("utf-8"),
        signing_input.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return signing_input + "." + _b64e(signature)


def decode_access_token(token: str) -> Dict[str, Any]:
    """校验签名、算法、签发方与有效期，返回 payload。失败抛 TokenError。"""
    if not isinstance(token, str) or not token.strip():
        raise TokenError("令牌为空")
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise TokenError("令牌格式错误")
    header_part, payload_part, signature_part = parts
    try:
        header = json.loads(_b64d(header_part))
    except Exception as exc:
        raise TokenError("令牌头部非法") from exc
    if header.get("alg") != "HS256":
        raise TokenError("不支持的签名算法")

    expected = hmac.new(
        settings.auth.jwt_secret.encode("utf-8"),
        f"{header_part}.{payload_part}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        actual = _b64d(signature_part)
    except Exception as exc:
        raise TokenError("签名格式错误") from exc
    if not hmac.compare_digest(expected, actual):
        raise TokenError("签名校验失败")

    try:
        payload = json.loads(_b64d(payload_part))
    except Exception as exc:
        raise TokenError("令牌载荷非法") from exc
    if payload.get("iss") != settings.auth.jwt_issuer:
        raise TokenError("令牌签发方不匹配")
    if int(payload.get("exp", 0)) <= int(time.time()):
        raise TokenError("令牌已过期")
    if not payload.get("sub"):
        raise TokenError("令牌缺少用户标识")
    return payload


def authenticate(username: str, password: str) -> Optional[Dict[str, Any]]:
    """查用户表校验用户名密码，成功返回用户（不含密码哈希）。"""
    return sqlite_db.verify_user(username, password)


def login(username: str, password: str) -> Optional[Dict[str, Any]]:
    """登录成功返回 token、用户信息和三表联查出的可访问老人。"""
    user = authenticate(username, password)
    if not user:
        return None
    return {
        "access_token": create_access_token(user),
        "token_type": "Bearer",
        "expires_in": settings.auth.jwt_expire_seconds,
        "user": user,
        "accessible_elders": sqlite_db.list_accessible_elders(user),
    }


def user_from_token(token: str) -> Dict[str, Any]:
    """校验 JWT 并回查用户表；角色/区域以库内当前值为准，避免旧令牌越权。"""
    payload = decode_access_token(token)
    user = sqlite_db.get_user(payload["sub"])
    if not user or not user.get("active"):
        raise TokenError("用户不存在或已停用")
    return user


def accessible_elder_ids(user: Dict[str, Any]) -> List[str]:
    """三表联查得到该用户可访问的老人 ID 列表。"""
    return [e["elder_id"] for e in sqlite_db.list_accessible_elders(user)]


__all__ = [
    "TokenError", "create_access_token", "decode_access_token",
    "authenticate", "login", "user_from_token", "accessible_elder_ids",
]
