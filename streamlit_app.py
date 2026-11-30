"""养老智能体 care-agent 的 Streamlit 前端。

通过 HTTP 调用 care_agent/api.py 暴露的 FastAPI 端点（默认 127.0.0.1:8000）。
启动方式：
    python -m streamlit run streamlit_app.py --server.port 8501
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from typing import Any, Dict, Optional

import altair as alt
import pandas as pd
import requests
import streamlit as st

METRIC_CN = {
    "blood_pressure": "血压", "heart_rate": "心率", "sleep": "睡眠",
    "medication": "用药", "blood_glucose": "血糖",
    "activity_participation": "活动参与",
}
FIELD_CN = {
    "systolic": "收缩压", "diastolic": "舒张压", "hours": "睡眠时长",
    "night_wakeups": "夜间醒来次数", "night_out_of_bed": "夜间离床次数",
    "skipped_days": "漏服天数", "duration_min": "活动时长",
}
FLAG_CN = {
    "normal": "正常", "high": "偏高", "low": "偏低", "missing": "漏服",
}
ROLES = ["caregiver", "operator", "family", "elder", "admin"]
CHANNELS = ["backend", "wecom", "miniapp", "bedside"]
ACTIONS = ["register", "cancel", "checkin"]
ACTION_LABELS = {"register": "报名", "cancel": "取消", "checkin": "签到"}
ROLE_LABELS = {
    "caregiver": "👩‍⚕️  护理师",
    "operator": "🧑‍💼  运营人员",
    "family": "👨‍👩‍👧  家属",
    "elder": "👴  老人",
    "admin": "🛡️  管理员",
}
CHANNEL_LABELS = {
    "backend": "🖥️  管理后台",
    "wecom": "💬  企业微信",
    "miniapp": "📱  小程序",
    "bedside": "🛏️  床头屏",
}

MAX_TURNS = 30
HISTORY_LIMIT = MAX_TURNS * 2
DEFAULT_API_BASE = "http://127.0.0.1:8000"
DEFAULT_ACTOR = "CG1001"
DEFAULT_ELDER = "E20261027001"
HANDLED_KEYS = {
    "text", "data_as_of", "risk_hint", "need_human",
    "review_ticket_id", "sources", "buttons",
}

st.set_page_config(
    page_title="养老智能体 · care-agent",
    layout="wide",
    initial_sidebar_state="collapsed",
)

_CSS = """
<style>
:root{
  --navy:#1F4E79; --blue:#2C6E9B; --sky:#5B8FA8;
  --cream:#F7F5F0; --paper:#FFFFFF; --ice:#EAF1F6;
  --ink:#243746; --muted:#5F6B75;
  --teal:#2E7D74; --amber:#D98A4A; --red:#C65D5D;
  --r-lg:20px; --r-md:14px; --r-sm:10px;
}
.stApp,[data-testid="stAppViewContainer"]{background:var(--cream);}
.block-container{padding:24px 32px 88px 32px;max-width:1500px;}

/* 顶部品牌栏 */
.ca-hero{
  position:relative;overflow:hidden;
  background:linear-gradient(120deg,#1F4E79 0%,#2C6E9B 56%,#5B8FA8 100%);
  border-radius:var(--r-lg);padding:24px 32px;color:#fff;margin-bottom:24px;
  box-shadow:0 14px 34px rgba(31,78,121,.24),inset 0 1px 0 rgba(255,255,255,.28);
}
.ca-hero:before{content:"";position:absolute;right:-30px;top:-70px;width:240px;height:240px;border-radius:50%;background:radial-gradient(circle,rgba(255,255,255,.20),transparent 68%);}
.ca-hero-row{display:flex;align-items:center;gap:16px;position:relative;z-index:1;}
.ca-hero-icon{width:52px;height:52px;border-radius:14px;display:flex;align-items:center;justify-content:center;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);}
.ca-hero h1{font-size:28px;font-weight:600;margin:0;letter-spacing:.5px;}
.ca-hero p{font-size:14px;margin:6px 0 0;opacity:.92;}

/* 左控台：玻璃拟态 */
.ca-console{
  background:rgba(255,255,255,.74);
  backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);
  border:1px solid rgba(255,255,255,.78);
  border-radius:var(--r-lg);padding:24px;
  box-shadow:0 10px 30px rgba(31,78,121,.10),0 2px 8px rgba(31,78,121,.05);
}
.ca-console-title{font-size:18px;font-weight:600;color:var(--navy);margin:0 0 4px;display:flex;align-items:center;gap:8px;}
.ca-console-sub{font-size:12px;color:var(--muted);margin:0 0 24px;}
.ca-field-label{font-size:13px;font-weight:600;color:var(--ink);margin:0 0 8px;display:flex;align-items:center;gap:6px;}
.ca-status{display:inline-block;font-size:13px;font-weight:600;margin-top:8px;}
.ca-status.ok{color:var(--teal);}
.ca-status.bad{color:var(--red);}

/* 对话区外壳 */
.ca-chat-shell{
  background:rgba(255,255,255,.56);
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
  border:1px solid rgba(255,255,255,.72);
  border-radius:var(--r-lg);padding:24px;min-height:560px;
  box-shadow:0 10px 30px rgba(31,78,121,.08);
}
.ca-chat-subtitle{font-size:13px;color:var(--muted);margin:0 0 24px;padding-left:10px;border-left:3px solid var(--sky);line-height:1.6;}

/* 聊天气泡 */
[data-testid="stChatMessage"]{margin-bottom:16px;animation:caFloat .28s ease both;}
[data-testid="stChatMessage"] [data-testid="stChatMessageContent"]{border-radius:var(--r-md);padding:6px 4px;}
[data-testid="stChatMessage"]:has(.ca-user-marker){flex-direction:row-reverse;}
[data-testid="stChatMessage"]:has(.ca-user-marker) [data-testid="stChatMessageContent"]{
  flex:0 1 auto;background:linear-gradient(135deg,#2C6E9B,#1F4E79);color:#fff;
  border-radius:var(--r-md) var(--r-md) 4px var(--r-md);
  padding:12px 16px;max-width:660px;
  box-shadow:0 8px 20px rgba(31,78,121,.26);
}
[data-testid="stChatMessage"]:has(.ca-user-marker) [data-testid="stMarkdownContainer"],
[data-testid="stChatMessage"]:has(.ca-user-marker) [data-testid="stMarkdownContainer"] p{color:#fff;}
[data-testid="stChatMessage"]:has(.ca-ai-marker) [data-testid="stChatMessageContent"]{
  background:var(--paper);border:1px solid rgba(31,78,121,.09);
  border-radius:4px var(--r-md) var(--r-md) var(--r-md);
  padding:16px 20px;max-width:780px;
  box-shadow:0 10px 26px rgba(31,78,121,.10),0 2px 6px rgba(31,78,121,.05);
}
.ca-user-marker,.ca-ai-marker{display:inline-block;width:0;height:0;overflow:hidden;}

/* 空态 */
.ca-empty{text-align:center;padding:96px 16px;color:var(--muted);}
.ca-empty-icon{width:64px;height:64px;margin:0 auto 16px;border-radius:18px;display:flex;align-items:center;justify-content:center;background:linear-gradient(135deg,#EAF1F6,#DCE9F2);}
.ca-empty-title{font-size:18px;font-weight:600;color:var(--navy);margin-bottom:8px;}
.ca-empty-desc{font-size:13px;line-height:1.8;}

/* 输入区悬浮 */
[data-testid="stChatInput"]{
  position:sticky;bottom:0;z-index:5;
  background:rgba(247,245,240,.88);backdrop-filter:blur(12px);
  padding:12px 0 6px 0;border-radius:16px;
}
[data-testid="stChatInput"] textarea{
  border-radius:16px !important;border:1px solid rgba(31,78,121,.18) !important;
  box-shadow:0 8px 22px rgba(31,78,121,.14) !important;
  padding:12px 16px !important;background:#fff !important;
}
[data-testid="stChatInput"] button{border-radius:12px !important;}

/* 通用控件 */
.stTextInput>div>div>input,.stSelectbox>div>div>div,[data-baseweb="select"]>div{
  border-radius:var(--r-sm) !important;border:1px solid rgba(31,78,121,.14) !important;background:#fff !important;
}
.stTextInput>div>div>input:focus,[data-baseweb="select"]>div:focus-within{border-color:var(--blue) !important;box-shadow:0 0 0 2px rgba(44,110,155,.14) !important;}
.stButton>button{
  border:none;border-radius:var(--r-sm);font-weight:600;padding:8px 18px;
  background:linear-gradient(120deg,#1F4E79,#2C6E9B);color:#fff;
  box-shadow:0 6px 16px rgba(31,78,121,.22);
  transition:transform .16s ease,box-shadow .16s ease;
}
.stButton>button:hover{transform:translateY(-2px);box-shadow:0 10px 22px rgba(31,78,121,.30);}
.stButton>button:active{transform:translateY(0);}
.streamlit-expanderHeader{border-radius:var(--r-sm) !important;background:rgba(234,241,246,.7) !important;color:var(--navy) !important;font-weight:600 !important;border:1px solid rgba(31,78,121,.08) !important;}
.stTabs [data-baseweb="tab-list"]{gap:8px;}
.stTabs [data-baseweb="tab"]{border-radius:10px 10px 0 0;font-weight:600;color:var(--muted);}
.stTabs [aria-selected="true"]{color:var(--navy) !important;border-bottom:2px solid var(--blue) !important;}
.stAlert{border-radius:var(--r-sm) !important;}

@keyframes caFloat{from{opacity:0;transform:translateY(8px);}to{opacity:1;transform:translateY(0);}}

/* 老人档案可视化卡片 */
.ca-profile-hero{display:flex;align-items:center;gap:20px;padding:24px 28px;border-radius:var(--r-lg);background:linear-gradient(120deg,#1F4E79 0%,#2C6E9B 56%,#5B8FA8 100%);color:#fff;margin:6px 0 20px;box-shadow:0 12px 30px rgba(31,78,121,.22);}
.ca-profile-avatar{width:64px;height:64px;flex:0 0 64px;border-radius:18px;display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:600;background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.36);}
.ca-profile-name{font-size:24px;font-weight:600;letter-spacing:.5px;}
.ca-profile-id{font-size:13px;font-weight:400;opacity:.85;margin-left:10px;}
.ca-profile-sub{font-size:14px;margin-top:6px;opacity:.92;}
.ca-tag{display:inline-block;padding:5px 12px;border-radius:999px;font-size:13px;margin:3px 6px 3px 0;background:#EAF1F6;color:#1F4E79;border:1px solid rgba(31,78,121,.12);}
.ca-tag.warn{background:#FDF0EF;color:#8C3A3A;border-color:rgba(198,93,93,.28);}
.ca-tag.calm{background:#EAF6F2;color:#2E7D74;border-color:rgba(46,125,116,.24);}
.ca-section-title{font-size:15px;font-weight:600;color:var(--navy);margin:18px 0 8px;padding-left:10px;border-left:3px solid var(--sky);}
.ca-note{background:rgba(255,255,255,.72);border:1px solid rgba(31,78,121,.10);border-radius:var(--r-md);padding:14px 18px;color:var(--ink);font-size:14px;line-height:1.7;}
</style>
"""

st.markdown(_CSS, unsafe_allow_html=True)


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _init_state() -> None:
    defaults = {
        "api_base": DEFAULT_API_BASE,
        "role": "caregiver",
        "actor_id": DEFAULT_ACTOR,
        "elder_id": DEFAULT_ELDER,
        "channel": "backend",
        "qa_history": [],
        "token": "",
        "current_user": None,
        "accessible_elders": [],
        "qa_input_seq": 0,
        "qa_preset": "",
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)
    _migrate_history()


def _migrate_history() -> None:
    hist = st.session_state.get("qa_history") or []
    if hist and isinstance(hist[0], dict) and "query" in hist[0]:
        converted = []
        for item in reversed(hist):
            converted.append({"role": "user", "content": item.get("query", ""), "ts": ""})
            raw = item.get("answer")
            text = raw.get("text", "") if isinstance(raw, dict) else str(raw or "")
            converted.append({"role": "assistant", "content": text, "raw": raw, "ts": ""})
        st.session_state.qa_history = converted[-HISTORY_LIMIT:]


@st.cache_data(ttl=30, show_spinner=False)
def _health(base: str):
    try:
        resp = requests.get(base.rstrip("/") + "/healthz", timeout=3)
        resp.raise_for_status()
        return True, resp.json()
    except Exception:
        return False, None


def _clear_login() -> None:
    st.session_state.token = ""
    st.session_state.current_user = None
    st.session_state.accessible_elders = []
    st.session_state.qa_history = []


def _request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Dict[str, Any]] = None,
    timeout: int = 10,
    auth: bool = True,
):
    """统一 HTTP 请求封装：自动携带 JWT；401 时清除登录态并提示重新登录。"""
    base = st.session_state.get("api_base", DEFAULT_API_BASE).strip().rstrip("/")
    url = base + path
    headers: Dict[str, str] = {}
    if auth and st.session_state.get("token"):
        headers["Authorization"] = "Bearer " + st.session_state["token"]
    try:
        resp = requests.request(method, url, params=params, json=json_body,
                                headers=headers, timeout=timeout)
        if resp.status_code == 401 and auth:
            _clear_login()
            st.warning("登录已失效，请重新登录。")
            st.rerun()
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.ConnectionError:
        st.error(f"无法连接后端（{base}）。请先在另一个终端运行 `python main.py`。")
    except requests.exceptions.Timeout:
        st.error(f"请求超时（{timeout} 秒）：{method} {path}")
    except requests.exceptions.HTTPError:
        detail = ""
        try:
            payload = resp.json()
            detail = payload.get("detail", str(payload))
        except Exception:
            detail = resp.text[:200]
        st.error(f"请求失败 HTTP {resp.status_code}：{detail}")
    except ValueError:
        st.error("后端返回的不是合法 JSON，请检查服务状态。")
    return None


def _render_login() -> None:
    """未登录时展示登录页，登录成功后写入 JWT 与三表联查出的老人范围。"""
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.markdown('<div class="ca-console">', unsafe_allow_html=True)
        st.markdown('<p class="ca-console-title">账号登录</p>', unsafe_allow_html=True)
        st.markdown('<p class="ca-console-sub">JWT 鉴权 · 三表联查确认访问权限</p>', unsafe_allow_html=True)
        with st.form("login_form"):
            username = st.text_input("用户名", placeholder="例如：liu / family1 / admin")
            password = st.text_input("密码", type="password",
                                     placeholder="初始密码 123456，管理员 admin123")
            submitted = st.form_submit_button("登录", use_container_width=True)
        if submitted:
            if not username.strip() or not password:
                st.warning("请输入用户名和密码。")
            else:
                with st.spinner("登录中…"):
                    data = _request(
                        "POST", "/v1/auth/login",
                        json_body={"username": username.strip(), "password": password},
                        auth=False,
                    )
                if data and data.get("access_token"):
                    user = data["user"]
                    st.session_state.token = data["access_token"]
                    st.session_state.current_user = user
                    st.session_state.accessible_elders = data.get("accessible_elders") or []
                    st.session_state.actor_id = user["user_id"]
                    st.session_state.role = user["role"]
                    ids = [e["elder_id"] for e in st.session_state.accessible_elders]
                    st.session_state.elder_id = ids[0] if ids else ""
                    st.success(f"欢迎，{user.get('display_name', user['user_id'])}")
                    st.rerun()
        with st.expander("演示账号", expanded=True):
            st.markdown(
                "| 用户名 | 密码 | 角色 | 可访问老人 |\n"
                "|---|---|---|---|\n"
                "| `liu` | `123456` | 护理师 | 李奶奶、王爷爷 |\n"
                "| `chen` | `123456` | 护理师 | 王爷爷、张奶奶 |\n"
                "| `zhao` | `123456` | 运营 | 区域老人 |\n"
                "| `family1` | `123456` | 家属 | 李奶奶 |\n"
                "| `family3` | `123456` | 家属 | 王爷爷 |\n"
                "| `elder1` | `123456` | 老人 | 本人 |\n"
                "| `admin` | `admin123` | 管理员 | 全部 |\n"
            )
        st.markdown('</div>', unsafe_allow_html=True)
    with right:
        st.markdown('<div class="ca-console">', unsafe_allow_html=True)
        st.markdown('<p class="ca-console-title">使用说明</p>', unsafe_allow_html=True)
        st.markdown(
            "1. 先启动后端：`python main.py`\n"
            "2. 登录成功后自动携带 JWT，无需手动填写身份\n"
            "3. 可访问老人由 **用户表 / 老人表 / 用户-老人关系表** 联查决定\n"
            "4. 越权访问老人、冒用操作人将被后端拒绝（403）\n"
        )
        st.markdown('</div>', unsafe_allow_html=True)


def _render_ai_details(raw: Any) -> None:
    """在 AI 气泡内补充风险、转人工、来源溯源与链路信息。"""
    if not isinstance(raw, dict):
        return
    risk = raw.get("risk_hint")
    if risk:
        st.markdown(
            f'<div style="background:#FDF0EF;border-left:4px solid {_e("#C65D5D")};'
            f'border-radius:8px;padding:8px 12px;margin:8px 0;color:#8C3A3A;font-size:13px;">'
            f'风险提示：{_e(risk)}</div>',
            unsafe_allow_html=True,
        )
    if raw.get("need_human"):
        st.markdown(
            f'<div style="background:#FBF3E8;border-left:4px solid {_e("#D98A4A")};'
            f'border-radius:8px;padding:8px 12px;margin:8px 0;color:#8A5A21;font-size:13px;">'
            f'需要人工复核 · 工单 {_e(raw.get("review_ticket_id") or "生成中")}</div>',
            unsafe_allow_html=True,
        )
    if raw.get("data_as_of"):
        st.caption(f"数据时间：{_e(raw['data_as_of'])}")

    sources = raw.get("sources") or []
    buttons = raw.get("buttons") or []
    extra = {k: v for k, v in raw.items() if k not in HANDLED_KEYS}
    if not (sources or buttons or extra):
        return
    with st.expander("查看依据与链路详情", expanded=False):
        if sources:
            st.caption(f"来源溯源（{len(sources)} 条）")
            for src in sources:
                st.markdown(
                    f"**{_e(src.get('title'))}** · {_e(src.get('doc_type'))} · "
                    f"score={_e(src.get('score'))}"
                )
                if src.get("snippet"):
                    st.caption(str(src["snippet"])[:240])
        if buttons:
            st.caption("建议操作")
            for btn in buttons:
                st.json(btn)
        if extra:
            st.caption("链路信息")
            st.json(extra)


def _render_elder_profile(data: Dict[str, Any]) -> None:
    """老人档案：可视化卡片 + 指标块，不再打印 JSON。"""
    name = str(data.get("name") or "-")
    elder_id = str(data.get("elder_id") or "-")
    age = data.get("age")
    room = str(data.get("room") or "-")
    building = str(data.get("building") or "-")
    care_level = str(data.get("care_level") or "-")
    risks = data.get("risk_tags") or []
    family = data.get("authorized_family") or []
    notes = str(data.get("notes") or "暂无备注")

    st.markdown(
        '<div class="ca-profile-hero">'
        '<div class="ca-profile-avatar">' + _e(name[:1]) + '</div>'
        '<div><div class="ca-profile-name">' + _e(name) +
        '<span class="ca-profile-id">' + _e(elder_id) + '</span></div>'
        '<div class="ca-profile-sub">' + _e(room) + " · " + _e(building) +
        " · " + _e(care_level) + '</div></div></div>',
        unsafe_allow_html=True,
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("年龄", f"{age} 岁" if age not in (None, "") else "-")
    m2.metric("房间", room)
    m3.metric("楼栋", building)
    m4.metric("风险项", f"{len(risks)} 项")

    st.markdown('<div class="ca-section-title">风险标签</div>', unsafe_allow_html=True)
    if risks:
        st.markdown("".join(
            '<span class="ca-tag ' +
            ("warn" if str(x) in ("跌倒风险", "高血压", "糖尿病") else "calm") +
            '">' + _e(x) + '</span>' for x in risks
        ), unsafe_allow_html=True)
    else:
        st.caption("暂无风险标签")

    st.markdown('<div class="ca-section-title">授权家属</div>', unsafe_allow_html=True)
    if family:
        st.markdown("".join(f'<span class="ca-tag">{_e(x)}</span>' for x in family),
                    unsafe_allow_html=True)
    else:
        st.caption("暂无授权家属")

    st.markdown('<div class="ca-section-title">照护备注</div>', unsafe_allow_html=True)
    st.markdown(f'<div class="ca-note">{_e(notes)}</div>', unsafe_allow_html=True)


def _render_health_chart(records: list) -> None:
    """健康数据：中文折线图，数据点可悬停/点击查看数值。"""
    series: Dict[str, Dict[str, list]] = {}
    detail_rows: list = []

    for rec in records:
        metric = str(rec.get("metric") or "")
        metric_cn = METRIC_CN.get(metric, metric)
        value = rec.get("value")
        flag = FLAG_CN.get(str(rec.get("flag") or ""), "")
        unit = str(rec.get("unit") or "")
        raw_ts = str(rec.get("ts") or "")
        short_ts = raw_ts[5:16].replace("T", " ") if len(raw_ts) >= 16 else raw_ts

        pairs = []
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            pairs.append((metric_cn, float(value)))
        elif isinstance(value, dict):
            for key, val in value.items():
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    pairs.append((FIELD_CN.get(str(key), str(key)), float(val)))

        for field_cn, num in pairs:
            idx = len(detail_rows)
            pts = series.setdefault(metric_cn, {}).setdefault(field_cn, [])
            pts.append((short_ts, num, unit, flag, field_cn, raw_ts, idx))
            detail_rows.append({
                "时间": short_ts, "指标": metric_cn, "项目": field_cn,
                "数值": num, "单位": unit, "状态": flag,
                "来源": str(rec.get("source_system") or ""),
            })

    if not detail_rows:
        st.info("没有可绘制的数值型健康数据。")
        return

    for metric_cn, fields in series.items():
        cols = st.columns(min(3, max(len(fields), 1)))
        for idx, (field_cn, pts) in enumerate(fields.items()):
            latest = pts[-1]
            label = f"{metric_cn} · {field_cn}"
            cols[idx % len(cols)].metric(
                label, f"{latest[1]:g} {latest[2]}".strip(),
                delta=latest[3] or None,
            )

    df = pd.DataFrame(detail_rows)
    df["序号"] = list(range(len(df)))

    st.caption("数值明细（横向阅读，最新记录在最后）")
    st.dataframe(
        df[["时间", "指标", "项目", "数值", "单位", "状态"]],
        use_container_width=True, hide_index=True,
    )

    with st.expander("查看趋势折线图（点击展开，按指标横向阅读）", expanded=False):
        metric_names = list(series.keys())
        chosen_metric = st.selectbox("选择指标", metric_names, key="health_chart_metric")
        sub = df[df["指标"] == chosen_metric].copy()
        time_order = list(dict.fromkeys(sub["时间"].tolist()))

        point_sel = alt.selection_point(on="click", nearest=True, fields=["序号"])
        base = alt.Chart(sub).encode(
            x=alt.X(
                "时间:N", title="时间", sort=time_order,
                axis=alt.Axis(labelAngle=-30, labelFontSize=11),
            ),
            y=alt.Y("数值:Q", title="数值", scale=alt.Scale(zero=False)),
            color=alt.Color("项目:N", title="项目", scale=alt.Scale(scheme="category10")),
            tooltip=[
                alt.Tooltip("项目:N", title="项目"),
                alt.Tooltip("时间:N", title="时间"),
                alt.Tooltip("数值:Q", title="数值", format=".6g"),
                alt.Tooltip("单位:N", title="单位"),
                alt.Tooltip("状态:N", title="状态"),
            ],
        ).add_params(point_sel)

        chart = base.mark_line(point=True, strokeWidth=2.5).properties(
            width=760, height=300,
            title=alt.TitleParams(
                f"{chosen_metric}趋势（点击数据点查看数值）",
                anchor="middle", color="#1F4E79", fontSize=16,
            ),
        )

        points = []
        try:
            selection = st.altair_chart(
                chart, use_container_width=True, key="health_trend_chart",
                on_select="rerun", selection_mode="points",
            )
            try:
                points = (selection or {}).get("selection", {}).get("points", [])
            except Exception:
                points = []
        except Exception:
            st.altair_chart(chart, use_container_width=True, key="health_trend_chart")

        if points:
            st.markdown('<div class="ca-section-title">选中的数据点</div>', unsafe_allow_html=True)
            for point in points[:5]:
                try:
                    row = detail_rows[int(point.get("序号"))]
                    st.markdown(
                        f"**{_e(row['时间'])} · {_e(row['项目'])}**："
                        f"{row['数值']:g} {_e(row['单位'])}（{_e(row['状态'])}）"
                    )
                except (ValueError, TypeError, IndexError, KeyError):
                    st.caption(f"已选中数据点：{point}")


_init_state()

st.markdown(
    """
<div class="ca-hero">
  <div class="ca-hero-row">
    <div class="ca-hero-icon">
      <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>
      </svg>
    </div>
    <div>
      <h1>养老智能体 · care-agent</h1>
      <p>护理问答 · 健康监测 · 活动管理 · 全程可追溯</p>
    </div>
  </div>
</div>
""",
    unsafe_allow_html=True,
)

if not st.session_state.get("token"):
    _render_login()
    st.stop()

# ============================ 顶部提问窗口 ============================
with st.container():
    st.markdown('<div class="ca-console">', unsafe_allow_html=True)
    st.markdown('<p class="ca-console-title">提问窗口</p>', unsafe_allow_html=True)
    st.markdown(
        '<p class="ca-console-sub">输入问题后点击「发送」，将调用 /v1/ask 问答接口（需先登录）</p>',
        unsafe_allow_html=True,
    )
    _input_key = f"qa_input_{st.session_state.qa_input_seq}"
    _qcol, _bcol = st.columns([5, 1], gap="small")
    with _qcol:
        st.text_input(
            "问题", value=st.session_state.qa_preset,
            placeholder="例如：李奶奶今天适合外出活动吗 ……",
            key=_input_key, label_visibility="collapsed",
        )
    with _bcol:
        top_send = st.button("发送", use_container_width=True, key="qa_send_btn")
    if top_send:
        prompt = str(st.session_state.get(_input_key, "") or "").strip()
        if not prompt:
            st.warning("请先在输入框中填写问题。")
        else:
            st.session_state.qa_history.append(
                {"role": "user", "content": prompt, "ts": _now()}
            )
            with st.spinner("智能体正在分析…"):
                result = _request(
                    "POST", "/v1/ask",
                    json_body={
                        "query": prompt,
                        "elder_id": st.session_state.get("elder_id", "").strip() or None,
                        "channel": st.session_state.get("channel", "backend"),
                    },
                    timeout=60,
                )
            if result is not None:
                text = result.get("text", "") if isinstance(result, dict) else str(result)
                st.session_state.qa_history.append(
                    {"role": "assistant", "content": text, "raw": result, "ts": _now()}
                )
                st.session_state.qa_history = st.session_state.qa_history[-HISTORY_LIMIT:]
                st.session_state.qa_preset = ""
                st.session_state.qa_input_seq += 1
                st.rerun()
            else:
                st.session_state.qa_history.pop()
    with st.expander("快捷提问（结合项目四类智能体能力）", expanded=False):
        _quick = [
            ("护理知识", "李奶奶的高血压日常护理要注意什么？"),
            ("健康数据", "李奶奶最近三天的血压情况怎么样？"),
            ("异常预警", "李奶奶有没有需要关注的健康异常？"),
            ("活动安排", "今天有哪些适合李奶奶参加的活动？"),
        ]
        _qcols = st.columns(4)
        for _i, (_label, _question) in enumerate(_quick):
            if _qcols[_i].button(_label, key=f"quick_q_{_i}"):
                st.session_state.qa_preset = _question
                st.session_state.qa_input_seq += 1
                st.rerun()
    st.markdown('</div>', unsafe_allow_html=True)

tabs = st.tabs(["智能问答", "老人档案", "健康数据", "活动查询", "活动操作", "审计日志", "服务状态"])

# ============================ 智能问答 ============================
with tabs[0]:
    ctrl_col, chat_col = st.columns([1, 2], gap="large")

    with ctrl_col:
        st.markdown('<div class="ca-console">', unsafe_allow_html=True)
        st.markdown('<p class="ca-console-title">对话控台</p>', unsafe_allow_html=True)
        st.markdown('<p class="ca-console-sub">配置身份与服务后，在右侧直接开始提问</p>', unsafe_allow_html=True)

        with st.expander("身份与角色（来自登录态）", expanded=True):
            user = st.session_state.get("current_user") or {}
            st.markdown('<p class="ca-field-label">当前用户</p>', unsafe_allow_html=True)
            st.caption(
                f"{user.get('display_name', '-')} · {user.get('user_id', '-')} · "
                f"{ROLE_LABELS.get(user.get('role'), user.get('role', '-'))}"
            )
            st.markdown('<p class="ca-field-label">角色</p>', unsafe_allow_html=True)
            st.caption(ROLE_LABELS.get(user.get("role"), user.get("role", "-")))
            st.markdown('<p class="ca-field-label">操作人 ID</p>', unsafe_allow_html=True)
            st.caption(user.get("user_id", "-"))
            accessible = st.session_state.get("accessible_elders") or []
            elder_options = [e["elder_id"] for e in accessible]
            st.markdown('<p class="ca-field-label">服务对象老人（仅有权限访问的）</p>',
                        unsafe_allow_html=True)
            if elder_options:
                st.selectbox(
                    "elder", elder_options, key="elder_id",
                    format_func=lambda v: (
                        f"{v} · {next((e.get('name', '') for e in accessible if e['elder_id'] == v), '')}"
                    ),
                    label_visibility="collapsed",
                )
            else:
                st.caption("当前账号未绑定老人")

        with st.expander("渠道与连接", expanded=False):
            st.markdown('<p class="ca-field-label">接入渠道</p>', unsafe_allow_html=True)
            st.selectbox(
                "channel", CHANNELS, key="channel",
                format_func=lambda v: CHANNEL_LABELS.get(v, v),
                label_visibility="collapsed",
            )
            st.markdown('<p class="ca-field-label">API 基址</p>', unsafe_allow_html=True)
            st.text_input("api", key="api_base", label_visibility="collapsed")
            ok, health_info = _health(st.session_state.get("api_base", DEFAULT_API_BASE))
            if ok:
                st.markdown(
                    f'<span class="ca-status ok">● 服务在线 · v{_e(health_info.get("version", "?"))}</span>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown('<span class="ca-status bad">● 服务离线 · 请先启动 main.py</span>', unsafe_allow_html=True)

        st.divider()
        if st.button("清空对话", use_container_width=True):
            st.session_state.qa_history = []
            st.toast("对话已清空")
        if st.button("退出登录", use_container_width=True):
            _clear_login()
            st.rerun()
        st.markdown('</div>', unsafe_allow_html=True)

    with chat_col:
        st.markdown('<div class="ca-chat-shell">', unsafe_allow_html=True)
        st.markdown(
            '<p class="ca-chat-subtitle">问题会经过编排层完整链路处理，结果包含来源溯源与风险提示</p>',
            unsafe_allow_html=True,
        )

        history = st.session_state.get("qa_history") or []
        if not history:
            st.markdown(
                """
<div class="ca-empty">
  <div class="ca-empty-icon">
    <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="#2C6E9B" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>
    </svg>
  </div>
  <div class="ca-empty-title">您好，我是养老智能助手</div>
  <div class="ca-empty-desc">可以询问护理知识、健康数据、活动安排等<br>每条回答都会附带来源依据与风险提示</div>
</div>
""",
                unsafe_allow_html=True,
            )
        else:
            for msg in history:
                if msg.get("role") == "user":
                    with st.chat_message("user", avatar="👤"):
                        st.markdown('<span class="ca-user-marker"></span>', unsafe_allow_html=True)
                        st.markdown(msg.get("content", ""))
                else:
                    with st.chat_message("assistant", avatar="🏥"):
                        st.markdown('<span class="ca-ai-marker"></span>', unsafe_allow_html=True)
                        st.markdown(msg.get("content", ""))
                        _render_ai_details(msg.get("raw"))

        st.markdown('</div>', unsafe_allow_html=True)

# ---- 老人档案 ----
with tabs[1]:
    st.header("老人档案")
    accessible_now = st.session_state.get("accessible_elders") or []
    elder_options = {e["elder_id"]: e.get("name", "") for e in accessible_now}
    elder_choices = list(elder_options) or [st.session_state.get("elder_id", DEFAULT_ELDER)]
    profile_elder = st.selectbox(
        "选择老人",
        options=elder_choices,
        format_func=lambda v: f"{v} · {elder_options.get(v, '')}",
        key="profile_elder_select",
    )
    if st.button("查询档案", key="profile_btn"):
        with st.spinner("查询中…"):
            data = _request("GET", f"/v1/elders/{profile_elder.strip()}")
        if data is not None:
            _render_elder_profile(data)

# ---- 健康数据 ----
with tabs[2]:
    st.header("健康数据")
    h1, h2 = st.columns(2)
    with h1:
        health_elder = st.selectbox(
            "选择老人",
            options=elder_choices,
            format_func=lambda v: f"{v} · {elder_options.get(v, '')}",
            key="health_elder_select",
        )
    with h2:
        metrics = st.text_input(
            "指标（中文或英文，逗号分隔，留空为全部）",
            placeholder="例如：心率,血压 或 heart_rate,blood_pressure",
        )
    h3, h4 = st.columns(2)
    with h3:
        start = st.text_input("开始时间", placeholder="2026-10-25")
    with h4:
        end = st.text_input("结束时间", placeholder="2026-10-27")
    if st.button("查询健康数据", key="health_btn"):
        params = {}
        if metrics.strip():
            reverse_metric = {cn: en for en, cn in METRIC_CN.items()}
            raw = [reverse_metric.get(m.strip(), m.strip())
                   for m in metrics.split(",") if m.strip()]
            params["metrics"] = ",".join(raw)
        if start.strip():
            params["start"] = start.strip()
        if end.strip():
            params["end"] = end.strip()
        with st.spinner("查询中…"):
            data = _request("GET", f"/v1/elders/{health_elder.strip()}/health", params=params)
        if data is not None:
            st.caption(f"共 {data.get('count', 0)} 条记录 · 下方为横向数值明细，折线图可点击展开")
            if data.get("records"):
                _render_health_chart(data["records"])
            else:
                st.info("没有符合条件的记录。")

# ---- 活动查询 ----
with tabs[3]:
    st.header("活动查询")
    a1, a2, a3 = st.columns(3)
    with a1:
        act_date = st.text_input("日期", placeholder="2026-10-27")
    with a2:
        building = st.text_input("楼栋", placeholder="A栋")
    with a3:
        act_type = st.text_input("活动类型", placeholder="文娱")
    if st.button("查询活动", key="act_query_btn"):
        params = {}
        if act_date.strip():
            params["date"] = act_date.strip()
        if building.strip():
            params["building"] = building.strip()
        if act_type.strip():
            params["type"] = act_type.strip()
        with st.spinner("查询中…"):
            data = _request("GET", "/v1/activities", params=params)
        if data is not None:
            st.caption(f"共 {data.get('count', 0)} 个活动")
            if data.get("activities"):
                st.dataframe(data["activities"], use_container_width=True)
            else:
                st.info("没有符合条件的活动。")

# ---- 活动操作 ----
with tabs[4]:
    st.header("活动报名 / 取消 / 签到")
    st.caption("写操作会记入审计日志，请如实填写操作人与原因。")
    o1, o2 = st.columns(2)
    with o1:
        act_id = st.text_input("活动 ID", placeholder="ACT20261027003")
    with o2:
        op_elder = st.text_input("老人 ID", value=st.session_state.get("elder_id", DEFAULT_ELDER), key="op_elder")
    p1, p2 = st.columns(2)
    with p1:
        action = st.selectbox("动作", ACTIONS, format_func=lambda v: ACTION_LABELS[v])
    with p2:
        st.markdown('<p class="ca-field-label">操作人（登录用户）</p>', unsafe_allow_html=True)
        st.caption(st.session_state.get("actor_id", "-"))
    reason = st.text_input("操作原因", placeholder="例如：老人主动要求参加")
    if st.button("提交操作", key="act_action_btn"):
        if not act_id.strip():
            st.warning("请填写活动 ID。")
        else:
            with st.spinner("提交中…"):
                result = _request(
                    "POST", f"/v1/activities/{act_id.strip()}/actions",
                    json_body={
                        "elder_id": op_elder.strip(),
                        "action": action,
                        "operator_id": st.session_state.get("actor_id", ""),
                        "reason": reason.strip(),
                    },
                )
            if result is not None:
                st.success(f"{ACTION_LABELS[action]}操作成功")
                st.json(result)

# ---- 审计日志 ----
with tabs[5]:
    st.header("审计日志")
    l1, l2, l3 = st.columns(3)
    with l1:
        trace_id = st.text_input("trace_id", placeholder="可选")
    with l2:
        audit_elder = st.text_input("老人 ID", placeholder="可选")
    with l3:
        limit = st.number_input("返回条数", min_value=1, max_value=1000, value=100)
    if st.button("查询日志", key="audit_btn"):
        params = {"limit": int(limit)}
        if trace_id.strip():
            params["trace_id"] = trace_id.strip()
        if audit_elder.strip():
            params["elder_id"] = audit_elder.strip()
        with st.spinner("查询中…"):
            data = _request("GET", "/v1/audit", params=params)
        if data is not None:
            records = data.get("records") or []
            st.caption(f"共 {len(records)} 条")
            if records:
                st.dataframe(records, use_container_width=True)
            else:
                st.info("没有符合条件的日志。")

# ---- 服务状态 ----
with tabs[6]:
    st.header("服务状态")
    if st.button("刷新服务信息", key="svc_btn"):
        with st.spinner("获取中…"):
            root = _request("GET", "/")
            endpoints = _request("GET", "/v1")
        if root is not None:
            st.json(root)
        if endpoints is not None:
            st.subheader("接口清单")
            st.table(endpoints.get("endpoints", []))
    st.caption(f"Swagger 调试地址：{st.session_state.get('api_base', DEFAULT_API_BASE).rstrip('/')}/docs")
