"""Streamlit 前端：调 FastAPI 问答接口（/qa/ask、/qa/search）。

启动：
    python scripts/serve_api.py        # 终端 A：接口服务（8000）
    streamlit run app/ui/streamlit_app.py   # 终端 B：页面（8501）
    python scripts/serve_ui.py         # 等价启动方式，端口读配置 UI_PORT
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
import streamlit as st  # noqa: E402

from app.config.settings import get_settings  # noqa: E402
from scripts.qa_client import base_url, call_ask, call_health, call_search  # noqa: E402

settings = get_settings()

KNOWLEDGE_TYPES = ["", "nursing", "institution", "emergency", "policy", "health"]
ROLES = ["", "caregiver", "nurse", "admin"]
HISTORY_TURNS = 6

st.set_page_config(page_title="养老知识库问答", page_icon="📚", layout="wide")
st.title("养老知识库问答")
st.caption("Dense + Sparse 召回 → RRF → BGE-Reranker 精排 → 生成答案，答案中的 [1][2] 对应下方引用")


def init_state() -> None:
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("api_base", base_url())


def history_payload() -> list[dict]:
    """把页面上的对话整理成接口需要的 history（去掉当前这条提问，只取最近几轮）。"""
    turns = [
        {"role": m["role"], "content": m["content"]}
        for m in st.session_state.messages[:-1]
        if m["role"] in ("user", "assistant") and m.get("content")
    ]
    return turns[-HISTORY_TURNS:]


def render_sources(sources: list[dict]) -> None:
    for source in sources:
        title = (f"[{source['index']}] {source.get('document_name') or source.get('doc_id')}"
                 f" · 第{source.get('page')}页 · 得分 {source['score']:.4f}"
                 + (f" · 精排 {source['rerank_score']:.4f}" if source.get("rerank_score") else ""))
        with st.expander(title, expanded=False):
            st.write(source["content"])
            if source.get("parent_content"):
                st.caption("Parent 上下文：" + source["parent_content"][:300])


def render_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        st.write(message["content"])
        if message.get("sources"):
            st.caption(f"mode={message.get('mode')} · {message.get('took_ms')}ms · "
                       f"命中 {message.get('count')} 条")
            render_sources(message["sources"])


def ask(query: str, options: dict) -> None:
    history = history_payload() if options["with_history"] else None
    common = dict(
        top_k=options["top_k"],
        knowledge_types=[options["knowledge_type"]] if options["knowledge_type"] else None,
        roles=[options["role"]] if options["role"] else None,
        use_rerank=options["use_rerank"],
        api_base=st.session_state.api_base,
    )
    if options["search_only"]:
        return call_search(query, **common)
    return call_ask(query, history=history, **common)


def sidebar() -> dict:
    with st.sidebar:
        st.header("设置")
        st.session_state.api_base = st.text_input("接口地址", value=st.session_state.api_base)
        top_k = st.slider("返回条数 top_k", 1, 10, settings.RETRIEVAL_TOP_K)
        knowledge_type = st.selectbox("知识分类", KNOWLEDGE_TYPES)
        role = st.selectbox("适用角色", ROLES)
        use_rerank = st.checkbox("启用 Reranker 精排", value=settings.RETRIEVAL_USE_RERANKER)
        search_only = st.checkbox("只检索不生成", value=False,
                                  help="调 /qa/search，调试召回效果用")
        with_history = st.checkbox("携带历史对话", value=True, disabled=search_only)

        st.divider()
        if st.button("检查服务状态"):
            try:
                st.json(call_health(api_base=st.session_state.api_base))
            except Exception as exc:  # noqa: BLE001
                st.error(f"检查失败：{exc}")
        if st.button("清空对话"):
            st.session_state.messages = []
            st.rerun()
        st.caption("服务未启动会提示连接失败，先跑 python scripts/serve_api.py")
    return {
        "top_k": top_k,
        "knowledge_type": knowledge_type,
        "role": role,
        "use_rerank": use_rerank,
        "search_only": search_only,
        "with_history": with_history,
    }


def main() -> None:
    init_state()
    options = sidebar()
    for message in st.session_state.messages:
        render_message(message)

    if query := st.chat_input("输入问题，例如：卧床老人如何预防压疮？"):
        st.session_state.messages.append({"role": "user", "content": query})
        render_message(st.session_state.messages[-1])

        with st.chat_message("assistant"):
            with st.spinner("检索中..."):
                try:
                    result = ask(query, options)
                except httpx.ConnectError:
                    st.error(f"连不上接口服务（{st.session_state.api_base}）。"
                             f"请先在另一个终端执行：python scripts/serve_api.py")
                    return
                except httpx.HTTPStatusError as exc:
                    st.error(f"接口返回错误：{exc.response.status_code} "
                             f"{exc.response.text[:200]}")
                    return
                except Exception as exc:  # noqa: BLE001
                    st.error(f"调用失败：{exc}")
                    return

            answer = result.get("answer") or ""
            if options["search_only"]:
                body = f"共命中 {result['count']} 条（只检索模式，未生成答案）"
            elif answer:
                body = answer
            else:
                body = f"未生成答案：{result.get('llm_error') or '未配置 LLM，只返回检索结果'}"
            st.write(body)
            st.caption(f"mode={result['mode']} · {result['took_ms']}ms · "
                       f"命中 {result['count']} 条 · 精排={'开' if result['use_rerank'] else '关'}")
            render_sources(result["sources"])

        st.session_state.messages.append({
            "role": "assistant",
            "content": body,
            "sources": result["sources"],
            "mode": result["mode"],
            "took_ms": result["took_ms"],
            "count": result["count"],
        })


main()
