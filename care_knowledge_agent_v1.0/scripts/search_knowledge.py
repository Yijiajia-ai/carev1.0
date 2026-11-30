"""检索冒烟：验证「Milvus 命中 Child -> 回 PG 取 Parent -> 拼上下文」整条链路。

用法：
    python scripts/search_knowledge.py "老人跌倒后应该怎么处理"
    python scripts/search_knowledge.py "交接班要注意什么" -k 3 --type institution
    python scripts/search_knowledge.py "压疮怎么预防" --role caregiver --no-parent
    python scripts/search_knowledge.py "老人跌倒后应该怎么处理" --no-rerank  # 只看召回效果
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.retrieval.retriever import KnowledgeRetriever  # noqa: E402

logger = get_logger(__name__)
PARENT_PREVIEW = 200


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="知识库检索冒烟")
    parser.add_argument("query", help="检索问题")
    parser.add_argument("-k", "--top-k", type=int, default=None, help="返回条数")
    parser.add_argument("--org-id", default=None, help="机构 ID，默认取配置")
    parser.add_argument("--type", default=None, help="知识分类，如 nursing / policy")
    parser.add_argument("--role", default=None, help="适用角色过滤，如 caregiver")
    parser.add_argument("--no-parent", action="store_true", help="不回 PostgreSQL 取 Parent")
    parser.add_argument("--no-rerank", action="store_true", help="跳过精排，只看召回结果")
    args = parser.parse_args()

    use_rerank = not args.no_rerank
    settings = get_settings()
    retriever = KnowledgeRetriever()
    hits = retriever.search(
        args.query,
        org_id=args.org_id,
        top_k=args.top_k,
        knowledge_types=[args.type] if args.type else None,
        roles=[args.role] if args.role else None,
        include_parent=not args.no_parent,
        use_rerank=use_rerank,
    )

    print(f"\n问题：{args.query}  （org={args.org_id or settings.DEFAULT_ORG_ID}"
          f"{'，分类=' + args.type if args.type else ''}"
          f"{'，角色=' + args.role if args.role else ''}"
          f"{'，精排=' + ('开' if use_rerank else '关')}）")
    print(f"命中 {len(hits)} 条\n")
    for i, hit in enumerate(hits, start=1):
        meta = hit.metadata
        print(f"========== 命中 {i} ==========")
        rerank_info = (f"  rerank_score={hit.rerank_score}(第{hit.rerank_rank}名)"
                       if hit.rerank_score is not None else "  (未精排)")
        print(f"rrf_score={hit.rrf_score}  dense_rank={hit.dense_rank}  "
              f"sparse_rank={hit.sparse_rank}{rerank_info}")
        print(f"{hit.chunk_id} | parent={hit.parent_id} | "
              f"{meta.get('document_name')} | 第{meta.get('page')}页 | {meta.get('knowledge_type')}")
        print("--- Child 原文 ---")
        print(hit.content)
        if hit.parent_content:
            print("--- Parent 上下文（前 %d 字）---" % PARENT_PREVIEW)
            print(hit.parent_content[:PARENT_PREVIEW])
        print()


if __name__ == "__main__":
    main()
