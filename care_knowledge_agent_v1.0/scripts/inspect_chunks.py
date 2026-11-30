"""抽检切分结果：切分参数是否合理，必须人工看一批 Child 才能定论。

用法：
    python scripts/inspect_chunks.py                            # 只看统计
    python scripts/inspect_chunks.py --doc-id DOC_POLI_001 -n 5 # 看某文档前 5 个 Child
    python scripts/inspect_chunks.py --random 50                # 随机抽 50 个 Child
    python scripts/inspect_chunks.py --parents                  # 看 Parent
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config.settings import BASE_DIR, get_settings  # noqa: E402

SHORT_HINT = 120


def load_chunks(chunks_dir: Path) -> list[dict]:
    payloads = [json.loads(p.read_text(encoding="utf-8"))
                for p in sorted(chunks_dir.rglob("*.chunks.json"))]
    return payloads


def show(payloads: list[dict], doc_id: str | None, limit: int, parents: bool) -> None:
    rows = []
    for payload in payloads:
        if doc_id and payload["doc_meta"].get("doc_id") != doc_id:
            continue
        rows.extend(payload["parents" if parents else "children"])
    if limit:
        rows = rows[:limit]

    for i, chunk in enumerate(rows, start=1):
        meta = chunk["metadata"]
        print(f"\n========== {'Parent' if parents else 'Child'} {i} ==========")
        print(f"{chunk['chunk_id']} | parent={chunk['parent_id']} | "
              f"page={chunk['page_no']} | {chunk['char_count']}字")
        print(f"路径：{meta.get('section_path')} | 条款：{meta.get('article')} | "
              f"类型：{meta.get('knowledge_type')}")
        print(chunk["content"])
    print(f"\n共展示 {len(rows)} 个块")


def main() -> None:
    args_parser = argparse.ArgumentParser(description="抽检切分结果")
    args_parser.add_argument("--doc-id", help="只看某份文档")
    args_parser.add_argument("-n", "--limit", type=int, default=0, help="展示数量")
    args_parser.add_argument("--random", type=int, default=0, help="随机抽取 N 个 Child")
    args_parser.add_argument("--parents", action="store_true", help="展示 Parent 而非 Child")
    args = args_parser.parse_args()

    chunks_dir = BASE_DIR / get_settings().CHUNK_DIR
    if not chunks_dir.exists():
        print(f"切分结果不存在，请先运行 scripts/split_documents.py：{chunks_dir}")
        return
    payloads = load_chunks(chunks_dir)

    all_children = [c for p in payloads for c in p["children"]]
    sizes = [c["char_count"] for c in all_children]
    by_type = Counter(c["metadata"].get("knowledge_type") for c in all_children)
    print(f"文档 {len(payloads)} 份 | Parent {sum(len(p['parents']) for p in payloads)} 个 "
          f"| Child {len(all_children)} 个")
    if sizes:
        print(f"Child 长度：均 {sum(sizes)/len(sizes):.0f} 字，"
              f"最短 {min(sizes)}，最长 {max(sizes)}，"
              f"<{SHORT_HINT} 字的短块 {sum(1 for s in sizes if s < SHORT_HINT)} 个")
        print(f"页码缺失：{sum(1 for c in all_children if c.get('page_no') is None)} 个")
    print("分类分布：", dict(by_type))

    if args.random:
        picked = random.sample(all_children, min(args.random, len(all_children)))
        for i, chunk in enumerate(picked, start=1):
            meta = chunk["metadata"]
            print(f"\n========== 随机 Child {i} ==========")
            print(f"{chunk['chunk_id']} | page={chunk['page_no']} | {chunk['char_count']}字 | "
                  f"{meta.get('section_path')}")
            print(chunk["content"])
    elif args.limit or args.doc_id:
        show(payloads, args.doc_id, args.limit or 10, args.parents)


if __name__ == "__main__":
    main()
