"""对 data/processed 下的 Markdown 做 Parent/Child 切分，结果写入 data/chunks。

产出：
    data/chunks/<分类>/<stem>.chunks.json   parents + children（含元数据与页码）
    data/chunks/summary.json                切分统计，用于评估参数是否合理

用法：
    python scripts/split_documents.py                       # 全量
    python scripts/split_documents.py --category policy     # 只切政策
    python scripts/split_documents.py --doc-id DOC_POLI_001 --sample 3
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import BASE_DIR, get_settings  # noqa: E402
from app.ingestion.document_loader import (  # noqa: E402
    iter_processed_documents,
    load_manifest,
)
from app.ingestion.document_splitter import (  # noqa: E402
    SHORT_CHUNK_HINT,
    ElderlyDocumentSplitter,
    split_by_document_type,
)

logger = get_logger(__name__)


def _stats(chunks: list[dict]) -> dict:
    sizes = [c["char_count"] for c in chunks] or [0]
    return {
        "count": len(chunks),
        "avg": round(sum(sizes) / len(sizes), 1),
        "min": min(sizes),
        "max": max(sizes),
        "short": sum(1 for s in sizes if s < SHORT_CHUNK_HINT),
        "no_page": sum(1 for c in chunks if c.get("page_no") is None),
    }


def split_one(loaded, splitter, out_dir: Path) -> dict:
    result = split_by_document_type(loaded, splitter)
    if not result.children:
        return {}

    category = loaded.doc_meta.get("knowledge_type", "misc")
    target_dir = out_dir / category
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(loaded.source_path).stem
    payload = {
        "doc_meta": loaded.doc_meta,
        "source_file": loaded.source_path,
        "split_at": datetime.now().isoformat(timespec="seconds"),
        **result.as_records(),
    }
    (target_dir / f"{stem}.chunks.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    child_stats = _stats(result.as_records()["children"])
    return {
        "doc_id": loaded.doc_id,
        "document_name": loaded.doc_meta.get("document_name"),
        "knowledge_type": category,
        "parents": len(result.parents),
        "children": child_stats,
    }


def main() -> None:
    setup_logging()
    args_parser = argparse.ArgumentParser(description="Parent/Child 切分")
    args_parser.add_argument("--category", help="只切指定分类，如 policy")
    args_parser.add_argument("--doc-id", help="只切指定 doc_id")
    args_parser.add_argument("--sample", type=int, default=0, help="打印前 N 个 Child 样例")
    args_parser.add_argument("--out-dir", help="输出目录，默认 data/chunks")
    args_parser.add_argument("--merge-sections", action="store_true",
                             help="碎片过多时，把同一 Parent 内相邻小节合并（政策类不合并）")
    args = args_parser.parse_args()

    settings = get_settings()
    out_dir = Path(args.out_dir) if args.out_dir else BASE_DIR / settings.CHUNK_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest(ROOT / "data" / "manifest.json")
    documents = iter_processed_documents(ROOT / "data" / "processed", manifest)
    if args.category:
        documents = [d for d in documents if d.doc_meta.get("knowledge_type") == args.category]
    if args.doc_id:
        documents = [d for d in documents if d.doc_id == args.doc_id]

    splitter = ElderlyDocumentSplitter(merge_sections=args.merge_sections)
    logger.info("待切分 %d 份（Parent %d~%d / Child overlap %d）",
                len(documents), splitter.parent_target, splitter.parent_max,
                splitter.child_overlap)

    summary, samples = [], []
    for loaded in documents:
        try:
            info = split_one(loaded, splitter, out_dir)
        except Exception as exc:
            logger.error("切分失败 %s：%s", loaded.doc_id, exc)
            continue
        if not info:
            logger.warning("无 Child 产出：%s", loaded.doc_id)
            continue
        summary.append(info)
        logger.info("[%s] %s | parent %d | child %d（均 %s 字，最短 %d）",
                    info["doc_id"], info["document_name"], info["parents"],
                    info["children"]["count"], info["children"]["avg"], info["children"]["min"])
        if args.sample and len(samples) < args.sample:
            payload = json.loads((out_dir / info["knowledge_type"]
                                  / f"{Path(loaded.source_path).stem}.chunks.json")
                                 .read_text(encoding="utf-8"))
            samples.extend(payload["children"][:args.sample - len(samples)])

    all_children = [s["children"] for s in summary]
    total = sum(c["count"] for c in all_children)
    avg = round(sum(c["avg"] * c["count"] for c in all_children) / total, 1) if total else 0
    short = sum(c["short"] for c in all_children)
    (out_dir / "summary.json").write_text(json.dumps({
        "documents": summary,
        "totals": {"documents": len(summary), "children": total,
                   "child_avg": avg, "short_children": short},
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    logger.info("切分完成：%d 份文档，Child %d 个（均 %s 字，其中 <%d 字的短块 %d 个）",
                len(summary), total, avg, SHORT_CHUNK_HINT, short)
    logger.info("输出目录：%s", out_dir.as_posix())

    for i, child in enumerate(samples, start=1):
        meta = child["metadata"]
        print(f"\n========== Child 样例 {i} ==========")
        print(f"chunk_id: {child['chunk_id']}  parent_id: {child['parent_id']}  "
              f"page: {child['page_no']}  chars: {child['char_count']}")
        print(f"路径: {meta.get('section_path')}  条款: {meta.get('article')}")
        print(child["content"])


if __name__ == "__main__":
    main()
