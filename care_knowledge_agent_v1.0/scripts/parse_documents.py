"""解析 data/raw/pdf 下的文档，清洗后写入 data/processed/<分类>/。

产出（每个 PDF 三个文件）：
    <stem>.md          清洗后的正文（保留标题层级）
    <stem>.pages.json  按页清洗后的文本 [{page_no, text}]，供 Chunk 记录来源页码
    <stem>.meta.json   解析元信息（doc_id、解析器、页数、字数、原始输出目录）

用法：
    python scripts/parse_documents.py                 # 全量
    python scripts/parse_documents.py --category nursing
    python scripts/parse_documents.py --limit 3       # 先跑 3 份验证效果
    python scripts/parse_documents.py --parser pypdf  # 强制降级解析器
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
from app.ingestion.cleaner import clean_pages  # noqa: E402
from app.ingestion.parser import get_parser, pages_from_existing  # noqa: E402

logger = get_logger(__name__)
args_from_cache = False  # 由 main 根据命令行参数设置
DATA_DIR = ROOT / "data"
MANIFEST = DATA_DIR / "manifest.json"
PROCESSED_DIR = DATA_DIR / "processed"


def load_manifest() -> list[dict]:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return data["documents"]


def parse_one(doc_meta: dict, parser) -> dict | None:
    pdf_path = ROOT / doc_meta["file_path"]
    if not pdf_path.exists():
        logger.error("文件不存在：%s", pdf_path)
        return None

    category = doc_meta["knowledge_type"]
    out_dir = PROCESSED_DIR / category
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = pdf_path.stem
    raw_dir = out_dir / "_mineru" / stem

    if args_from_cache:
        # 复用已有 MinerU 产物，只重跑清洗，避免重复跑模型（每份约 25 秒）
        pages = pages_from_existing(raw_dir)
        parser_name = "mineru"
        if not pages:
            logger.error("缓存中无 MinerU 产物：%s", raw_dir)
            return None
    else:
        parsed = parser.parse(pdf_path, raw_dir)
        pages, parser_name = parsed.pages, parsed.parser
    pages = clean_pages(pages)
    if not pages:
        logger.error("解析结果为空：%s", pdf_path.name)
        return None

    full_text = "\n\n".join(p.text for p in pages)
    (out_dir / f"{stem}.md").write_text(full_text + "\n", encoding="utf-8")
    (out_dir / f"{stem}.pages.json").write_text(
        json.dumps([{"page_no": p.page_no, "text": p.text} for p in pages],
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    meta = {
        "doc_id": doc_meta["doc_id"],
        "document_name": doc_meta["document_name"],
        "knowledge_type": category,
        "sub_type": doc_meta.get("sub_type"),
        "source_file": doc_meta["file_path"],
        "parser": parser_name,
        "page_count": len(pages),
        "char_count": len(full_text),
        "raw_output_dir": str(raw_dir) if raw_dir.exists() else None,
        "parsed_at": datetime.now().isoformat(timespec="seconds"),
    }
    (out_dir / f"{stem}.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def main() -> None:
    setup_logging()
    parser_args = argparse.ArgumentParser(description="解析 PDF 并输出到 data/processed")
    parser_args.add_argument("--category", help="只解析指定分类，如 nursing")
    parser_args.add_argument("--limit", type=int, default=0, help="每个分类最多解析几份")
    parser_args.add_argument("--parser", help="mineru / pypdf，默认按配置自动选择")
    parser_args.add_argument("--doc-id", help="只解析指定 doc_id")
    parser_args.add_argument("--from-cache", action="store_true",
                             help="复用 _mineru 已有产物，只重跑清洗（秒级）")
    args = parser_args.parse_args()

    global args_from_cache
    args_from_cache = args.from_cache
    documents = load_manifest()
    if args.category:
        documents = [d for d in documents if d["knowledge_type"] == args.category]
    if args.doc_id:
        documents = [d for d in documents if d["doc_id"] == args.doc_id]
    if args.limit:
        picked, seen = [], {}
        for doc in documents:
            key = doc["knowledge_type"]
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= args.limit:
                picked.append(doc)
        documents = picked

    parser = get_parser(args.parser)
    logger.info("解析器：%s，待解析 %d 份", parser.name, len(documents))

    ok, total_chars = 0, 0
    for doc_meta in documents:
        try:
            meta = parse_one(doc_meta, parser)
        except Exception as exc:
            logger.error("解析失败 %s：%s", doc_meta["doc_id"], exc)
            continue
        if meta:
            ok += 1
            total_chars += meta["char_count"]
            logger.info("[%s] %s | %d 页 | %d 字",
                        meta["doc_id"], meta["document_name"], meta["page_count"], meta["char_count"])

    logger.info("解析完成：成功 %d 份，累计 %d 字，输出目录 %s",
                ok, total_chars, PROCESSED_DIR.as_posix())


if __name__ == "__main__":
    main()
