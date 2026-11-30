"""加载 MinerU 解析产物，转成 LangChain Document。

输入为 scripts/parse_documents.py 的产出（每个 PDF 三个文件）：
    <stem>.md          清洗后的正文
    <stem>.pages.json  按页文本 [{page_no, text}]，用于给 Chunk 标注页码
    <stem>.meta.json   解析元信息
再合并 data/manifest.json 里的文档级元数据（机构、分类、角色、权限、版本、时效）。

页码必须在这一步就带上：后续不能用 Chunk 顺序推断 PDF 页码。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from langchain_core.documents import Document

from app.config.logging import get_logger
from app.ingestion.metadata_builder import build_document_metadata
from app.ingestion.parser import ParsedPage

logger = get_logger(__name__)


@dataclass
class LoadedDocument:
    """一份已解析文档：正文 + 页码归属 + 文档级元数据。"""

    document: Document
    pages: list[ParsedPage]
    doc_meta: dict
    source_path: str

    @property
    def knowledge_type(self) -> str:
        return self.doc_meta.get("knowledge_type", "")

    @property
    def doc_id(self) -> str:
        return self.doc_meta.get("doc_id", "")


def load_markdown(file_path: str | Path, metadata: dict) -> Document:
    """加载 MinerU 解析后的 Markdown 文件。"""
    path = Path(file_path)
    content = path.read_text(encoding="utf-8")
    return Document(page_content=content, metadata={**metadata, "source": str(path)})


def _load_pages(md_path: Path) -> list[ParsedPage]:
    pages_path = md_path.with_suffix(".pages.json")
    if not pages_path.exists():
        logger.warning("缺少页码文件：%s", pages_path.name)
        return []
    items = json.loads(pages_path.read_text(encoding="utf-8"))
    return [ParsedPage(page_no=int(i["page_no"]), text=i["text"]) for i in items]


def _load_parse_meta(md_path: Path) -> dict:
    meta_path = md_path.with_suffix(".meta.json")
    if not meta_path.exists():
        return {}
    return json.loads(meta_path.read_text(encoding="utf-8"))


def load_processed(md_path: str | Path, manifest_entry: dict | None = None) -> LoadedDocument:
    """加载一份已解析文档；未传清单条目时退化为 meta.json 中的信息。"""
    md_path = Path(md_path)
    parse_meta = _load_parse_meta(md_path)
    doc_meta = build_document_metadata(manifest_entry or {}, parse_meta)
    pages = _load_pages(md_path)
    document = load_markdown(md_path, doc_meta)
    return LoadedDocument(document=document, pages=pages, doc_meta=doc_meta,
                          source_path=str(md_path))


def load_manifest(manifest_path: str | Path) -> dict[str, dict]:
    """返回 {doc_id: 清单条目}。"""
    data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    return {d["doc_id"]: d for d in data["documents"]}


def iter_processed_documents(processed_dir: str | Path,
                             manifest: dict[str, dict]) -> list[LoadedDocument]:
    """遍历 data/processed 下的 Markdown（跳过 _mineru 原始产物目录）。"""
    root = Path(processed_dir)
    docs: list[LoadedDocument] = []
    for md_path in sorted(root.rglob("*.md")):
        if "_mineru" in md_path.parts:
            continue
        parse_meta = _load_parse_meta(md_path)
        doc_id = parse_meta.get("doc_id")
        entry = manifest.get(doc_id)
        if entry is None:
            logger.warning("清单中无对应条目，跳过：%s", md_path.name)
            continue
        docs.append(load_processed(md_path, entry))
    return docs
