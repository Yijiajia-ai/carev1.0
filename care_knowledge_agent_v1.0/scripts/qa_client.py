"""问答接口的命令行调用示例（httpx）。

先启动服务：
    python scripts/serve_api.py                 # 另开一个终端，默认 127.0.0.1:8000

再调用：
    python scripts/qa_client.py "卧床老人如何预防压疮"
    python scripts/qa_client.py "老人跌倒后应该怎么处理" -k 3 --role caregiver
    python scripts/qa_client.py "交接班要注意什么" --search        # 只检索，不生成
    python scripts/qa_client.py "压疮怎么预防" --json              # 输出原始 JSON，便于二次处理

在自己的代码里直接调用（不用起子进程）：
    import sys; sys.path.insert(0, '<项目根目录>')
    from scripts.qa_client import call_ask, call_search

    result = call_ask("卧床老人如何预防压疮", top_k=3, roles=["caregiver"])
    print(result["answer"])                 # 生成的答案（未配 LLM 时为 None）
    for s in result["sources"]:             # 引用溯源
        print(s["document_name"], s["page"], s["content"])
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import get_settings  # noqa: E402

logger = get_logger(__name__)
DEFAULT_TIMEOUT = 180  # CPU 上精排 + 生成较慢，超时留宽一点


def base_url(host: str | None = None, port: int | None = None) -> str:
    settings = get_settings()
    return f"http://{host or settings.API_HOST}:{port or settings.API_PORT}{settings.API_PREFIX}"


def call_ask(query: str, org_id: str | None = None, top_k: int | None = None,
             knowledge_types: list[str] | None = None, roles: list[str] | None = None,
             use_rerank: bool | None = None, history: list[dict] | None = None,
             timeout: int = DEFAULT_TIMEOUT, api_base: str | None = None, **kwargs) -> dict:
    """调用 POST /qa/ask，返回完整响应字典。

    api_base 可覆盖默认地址，形如 http://127.0.0.1:8000/api/v1。
    """
    payload = {"query": query}
    for key, value in (("org_id", org_id), ("top_k", top_k),
                       ("knowledge_types", knowledge_types), ("roles", roles),
                       ("use_rerank", use_rerank), ("history", history)):
        if value is not None:
            payload[key] = value
    response = httpx.post(f"{api_base or base_url(**kwargs)}/qa/ask", json=payload,
                          timeout=timeout)
    response.raise_for_status()
    return response.json()


def call_search(query: str, api_base: str | None = None, **kwargs) -> dict:
    """调用 POST /qa/search，只检索不生成。"""
    fields = {k: v for k, v in kwargs.items() if v is not None}
    response = httpx.post(f"{api_base or base_url()}/qa/search", json={"query": query, **fields},
                          timeout=DEFAULT_TIMEOUT)
    response.raise_for_status()
    return response.json()


def call_health(api_base: str | None = None, timeout: int = 10) -> dict:
    """调用 GET /health（在根路径上，不在 API_PREFIX 下），检查各依赖是否就绪。"""
    base = api_base or base_url()
    prefix = get_settings().API_PREFIX
    root = base[: -len(prefix)] if prefix and base.endswith(prefix) else base
    response = httpx.get(f"{root}/health", timeout=timeout)
    response.raise_for_status()
    return response.json()


def pretty(result: dict, with_context: bool = False) -> None:
    print(f"\n问题：{result['query']}  （mode={result['mode']}，{result['took_ms']}ms，"
          f"命中 {result['count']} 条，精排={'开' if result['use_rerank'] else '关'}）")
    if result.get("answer"):
        print(f"\n答案：\n{result['answer']}")
    elif result.get("llm_error"):
        print(f"\n（未生成答案：{result['llm_error']}）")
    print("\n引用：")
    for source in result["sources"]:
        print(f"  [{source['index']}] {source['score']:.4f}  "
              f"{source['document_name']} 第{source['page']}页  ({source['chunk_id']})")
        print(f"      {source['content'][:100]}")
    if with_context and result.get("context"):
        print("\n--- 上下文 ---\n" + result["context"])


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="调用知识问答接口")
    parser.add_argument("query", help="问题")
    parser.add_argument("-k", "--top-k", type=int, default=None)
    parser.add_argument("--org-id", default=None)
    parser.add_argument("--type", default=None, help="知识分类，如 nursing / policy")
    parser.add_argument("--role", default=None, help="适用角色，如 caregiver")
    parser.add_argument("--search", action="store_true", help="只调 /qa/search，不生成答案")
    parser.add_argument("--no-rerank", action="store_true", help="关闭精排")
    parser.add_argument("--json", action="store_true", dest="as_json", help="输出原始 JSON")
    parser.add_argument("--context", action="store_true", help="同时打印拼好的上下文")
    args = parser.parse_args()

    payload_kwargs = dict(
        org_id=args.org_id,
        top_k=args.top_k,
        knowledge_types=[args.type] if args.type else None,
        roles=[args.role] if args.role else None,
        use_rerank=False if args.no_rerank else None,
    )
    try:
        result = (call_search(args.query, **payload_kwargs) if args.search
                  else call_ask(args.query, **payload_kwargs))
    except httpx.ConnectError:
        print(f"连不上服务（{base_url()}），请先在另一个终端执行：python scripts/serve_api.py")
        sys.exit(1)
    except httpx.HTTPStatusError as exc:
        print(f"接口返回错误：{exc.response.status_code} {exc.response.text[:300]}")
        sys.exit(1)

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        pretty(result, with_context=args.context)


if __name__ == "__main__":
    main()
