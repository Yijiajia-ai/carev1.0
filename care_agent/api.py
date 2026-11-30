"""HTTP 接入层（FastAPI）。

登录：POST /v1/auth/login 签发 JWT。
鉴权：除导航与健康检查外，所有业务端点必须带 Authorization: Bearer <JWT>。
权限：身份来自 JWT 并回查用户表；可访问老人由 users + elders + user_elder 三表联查确定，
      不再信任请求体自报的 actor_id / role。

pydantic 模型必须定义在模块级，否则 /openapi.json 与 /docs 会 500。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .channels import gateway
from .channels.base import InboundMessage
from .data import repos, sqlite_db
from .schemas.common import Role
from .security.audit import audit_logger
from .security.auth import (
    TokenError,
    accessible_elder_ids,
    login as auth_login,
    user_from_token,
)
from .security.rbac import WRITE_ALLOWED_ROLES, build_scope

VERSION = "1.0.0"


# ---------------------------------------------------------------------------
# 请求模型（必须模块级）
# ---------------------------------------------------------------------------
class LoginIn(BaseModel):
    username: str = Field(..., description="登录名", examples=["liu"])
    password: str = Field(..., description="密码", examples=["123456"])


class AskIn(BaseModel):
    """统一问答入口。actor_id/role 仅为兼容旧调用方保留，实际身份取 JWT。"""

    query: str = Field(..., description="用户原话", examples=["李奶奶今天适合外出活动吗"])
    actor_id: str = Field("", description="兼容字段，实际身份取 JWT", examples=["CG1001"])
    role: str = Field("caregiver", description="兼容字段，实际角色取 JWT", examples=["caregiver"])
    elder_id: Optional[str] = Field(None, description="服务对象老人 ID",
                                    examples=["E20261027001"])
    channel: str = Field("backend", description="backend | wecom | miniapp | bedside")


class ActivityActionIn(BaseModel):
    """报名 / 取消 / 签到。写操作必须带原因，用于审计。"""

    elder_id: str = Field(..., examples=["E20261027001"])
    action: str = Field(..., description="register | cancel | checkin",
                        examples=["register"])
    operator_id: str = Field(..., description="操作人 ID，必须与登录用户一致",
                             examples=["CG1001"])
    reason: str = Field("", description="操作原因，写审计用")


def _parse_role(value: str) -> Role:
    try:
        return Role(value)
    except ValueError as exc:
        valid = ", ".join(r.value for r in Role)
        raise HTTPException(status_code=400, detail=f"role 取值非法，可选：{valid}") from exc


# ---------------------------------------------------------------------------
# JWT 鉴权与三表权限
# ---------------------------------------------------------------------------
def _bearer_token(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401, detail="缺少 Bearer Token，请先登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(
            status_code=401, detail="Bearer Token 为空",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


def get_current_user(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    """从 JWT 解析身份，并回查用户表确认账号仍有效。"""
    try:
        return user_from_token(_bearer_token(authorization))
    except TokenError as exc:
        raise HTTPException(
            status_code=401, detail=f"登录已失效：{exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def require_admin(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    if user.get("role") != Role.ADMIN.value:
        raise HTTPException(status_code=403, detail="仅管理员可访问")
    return user


def _accessible_ids(user: Dict[str, Any]) -> List[str]:
    ids = accessible_elder_ids(user)
    return ["*"] if user.get("role") == Role.ADMIN.value else ids


def _check_elder(user: Dict[str, Any], elder_id: Optional[str]) -> None:
    """结合三张表确认登录用户是否有权访问该老人。"""
    if not elder_id:
        return
    ids = _accessible_ids(user)
    if "*" not in ids and elder_id not in ids:
        raise HTTPException(
            status_code=403,
            detail=f"无权访问老人 {elder_id}（登录用户 {user['user_id']}）",
        )


def _scope_for(user: Dict[str, Any], allowed_elders: List[str]):
    return build_scope(
        user["user_id"],
        Role(user["role"]),
        allowed_elders=allowed_elders,
        allowed_areas=user.get("areas") or [],
    )


# ---------------------------------------------------------------------------
# 应用工厂
# ---------------------------------------------------------------------------
def create_app() -> FastAPI:
    app = FastAPI(
        title="care-agent",
        version=VERSION,
        description="养老智能体：登录鉴权 + 编排层 + 四子智能体 + 知识与数据层 + 安全治理层",
    )

    # ---- 导航：公开 ----
    @app.get("/", tags=["导航"])
    def index() -> Dict[str, Any]:
        return {
            "service": "care-agent",
            "version": VERSION,
            "docs": "/docs",
            "openapi": "/openapi.json",
            "health": "/healthz",
            "api_root": "/v1",
            "login": "POST /v1/auth/login",
            "hint": "先登录拿 JWT，再在 /docs 里用 Authorize 填入 Bearer Token 调试业务接口。",
        }

    @app.get("/v1", tags=["导航"])
    def api_index() -> Dict[str, Any]:
        return {
            "version": VERSION,
            "auth_required": "除 /v1/auth/login 外，下列接口均需 Authorization: Bearer <JWT>",
            "endpoints": [
                {"method": "POST", "path": "/v1/auth/login", "desc": "登录，签发 JWT"},
                {"method": "GET", "path": "/v1/auth/me", "desc": "当前用户与三表联查出的可访问老人"},
                {"method": "POST", "path": "/v1/ask", "desc": "统一问答入口（编排层）"},
                {"method": "GET", "path": "/v1/ask?query=…", "desc": "同上，查询串版本，调试用"},
                {"method": "GET", "path": "/v1/elders/{id}", "desc": "老人档案"},
                {"method": "GET", "path": "/v1/elders/{id}/health", "desc": "健康数据查询"},
                {"method": "GET", "path": "/v1/activities", "desc": "日常活动查询"},
                {"method": "POST", "path": "/v1/activities/{id}/actions", "desc": "报名 / 取消 / 签到"},
                {"method": "GET", "path": "/v1/audit", "desc": "审计日志（仅管理员）"},
            ],
        }

    # ---- 登录：公开 ----
    @app.post("/v1/auth/login", tags=["鉴权"])
    def login(body: LoginIn) -> Dict[str, Any]:
        result = auth_login(body.username, body.password)
        if result is None:
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        return result

    @app.get("/v1/auth/me", tags=["鉴权"])
    def me(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        return {
            "user": user,
            "accessible_elders": sqlite_db.list_accessible_elders(user),
        }

    # ---- 统一问答入口 ----
    @app.post("/v1/ask", tags=["编排层"])
    def ask(body: AskIn, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        """进入编排层。身份取自 JWT，老人范围取自三表联查。"""
        allowed = _accessible_ids(user)
        _check_elder(user, body.elder_id)
        role = Role(user["role"])
        msg = InboundMessage(
            channel=body.channel,
            user_id=user["user_id"],
            text=body.query,
            elder_id=body.elder_id,
            role=role,
            meta={
                "allowed_elders": allowed,
                "allowed_areas": user.get("areas") or [],
                "display_name": user.get("display_name", ""),
            },
        )
        result = gateway.handle(msg)
        result["actor_id"] = user["user_id"]
        result["role"] = role.value
        result["accessible_elders"] = allowed
        return result

    @app.get("/v1/ask", tags=["编排层"])
    def ask_get(
        query: str = Query(..., description="用户原话"),
        actor_id: str = Query("", description="兼容字段，实际身份取 JWT"),
        role: str = Query("caregiver", description="兼容字段，实际角色取 JWT"),
        elder_id: Optional[str] = Query(None),
        channel: str = Query("backend"),
        user: Dict[str, Any] = Depends(get_current_user),
    ) -> Dict[str, Any]:
        return ask(AskIn(query=query, actor_id=actor_id, role=role,
                         elder_id=elder_id, channel=channel), user)

    # ---- 接口 1：老人档案 ----
    @app.get("/v1/elders/{elder_id}", tags=["知识与数据层"])
    def get_elder(elder_id: str,
                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        _check_elder(user, elder_id)
        profile = repos.elder.get(elder_id)
        if not profile:
            raise HTTPException(status_code=404, detail=f"未找到老人 {elder_id}")
        return profile

    # ---- 接口 3：健康数据 ----
    @app.get("/v1/elders/{elder_id}/health", tags=["知识与数据层"])
    def get_health(elder_id: str, metrics: str = "", start: str = "", end: str = "",
                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        _check_elder(user, elder_id)
        mlist = [m for m in metrics.split(",") if m]
        rows = repos.health.query(elder_id, mlist, start, end)
        return {"elder_id": elder_id, "count": len(rows),
                "records": [r.__dict__ for r in rows]}

    # ---- 接口 5：活动查询 ----
    @app.get("/v1/activities", tags=["知识与数据层"])
    def list_activities(date: str = "", building: str = "",
                        activity_type: str = Query("", alias="type"),
                        user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        rows = repos.activity.search(date, building, activity_type)
        return {"count": len(rows), "activities": [a.__dict__ for a in rows]}

    # ---- 接口 6：报名/取消/签到 ----
    @app.post("/v1/activities/{activity_id}/actions", tags=["知识与数据层"])
    def activity_action(activity_id: str, body: ActivityActionIn,
                        user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        role = Role(user["role"])
        if role not in WRITE_ALLOWED_ROLES:
            raise HTTPException(status_code=403, detail=f"{role.value} 无权执行写操作")
        if body.operator_id != user["user_id"]:
            raise HTTPException(status_code=403, detail="操作人必须与登录用户一致")
        _check_elder(user, body.elder_id)
        if body.action == "register":
            rec = repos.activity.enroll(activity_id, body.elder_id,
                                        body.operator_id, role.value, body.reason)
        elif body.action == "cancel":
            rec = repos.activity.cancel(activity_id, body.elder_id,
                                        body.operator_id, role.value, body.reason)
        elif body.action == "checkin":
            rec = repos.activity.checkin(activity_id, body.elder_id,
                                         body.operator_id, role.value, body.reason)
        else:
            raise HTTPException(status_code=400,
                                detail=f"action 非法：{body.action}，可选 register|cancel|checkin")
        return rec.__dict__

    # ---- 审计（管理员） ----
    @app.get("/v1/audit", tags=["安全治理层"])
    def audit(trace_id: Optional[str] = None, elder_id: Optional[str] = None,
              limit: int = 100,
              user: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
        return {"records": audit_logger.query(trace_id, elder_id, limit)}

    @app.get("/healthz", tags=["运维"])
    def healthz() -> Dict[str, Any]:
        return {"ok": True, "version": VERSION}

    return app
