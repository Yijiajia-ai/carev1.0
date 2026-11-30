"""文档切分：Parent（1000~1500 字）+ Child（300~600 字），按文档类型差异化。

流程：
    清洗后 Markdown
      -> 标题归一化（中文标题转 # / ## / ###）
      -> MarkdownHeaderTextSplitter 识别章节层级
      -> 打包成 Parent（保留完整上下文）
      -> Parent 内按"章节 / 条款 / 应急阶段"生成 Child，过长才递归切

三条硬规则：
1. Child 优先按语义边界（条款、应急阶段、知识点）切，不为凑长度强行截断完整条款。
2. 条款与条款之间不产生 overlap；overlap 只在长块递归切分时生效。
3. Child 必须能回溯 parent_id、页码与章节路径。

参数是第一版实验值，需要在抽检检索效果后调整。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from langchain_core.documents import Document
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from app.config.logging import get_logger
from app.config.settings import get_settings
from app.ingestion.document_loader import LoadedDocument
from app.ingestion.metadata_builder import build_chunk_metadata
from app.ingestion.parser import ParsedPage

logger = get_logger(__name__)

# 子块目标长度：不同文档类型的结构密度不同，政策条文可长一些
CHILD_SIZE_BY_TYPE: dict[str, int] = {
    "nursing": 500,      # 教材：章节 / 知识点 / 操作步骤
    "institution": 450,  # 制度：制度名称 / 条款
    "emergency": 450,    # 预案：事件阶段 / 处理步骤
    "policy": 600,       # 政策：章 / 条 / 款
    "health": 500,       # 健康：疾病主题 / 监测指标
}
DEFAULT_CHILD_SIZE = 450
# 短于此长度的 Child 值得人工看一眼（不强行合并，政策短条款本身就有检索价值）
SHORT_CHUNK_HINT = 80

# —— 标题识别 ——
# 元信息标签行（文件编号：/ 适用角色：...）不是标题
_META_LABEL_RE = re.compile(r"^[\u4e00-\u9fff·、]{2,10}[：:]")
# 标题最长附加文字：超过则视为"标题 + 正文"混排，需要拆开
_HEADING_TITLE_MAX = 24
_HEADING_PATTERNS: tuple[tuple[re.Pattern, int], ...] = (
    (re.compile(r"^(第[一二三四五六七八九十百千]+[章篇])[、\s]?(.*)$"), 2),
    (re.compile(r"^(第[一二三四五六七八九十百千]+[节])[、\s]?(.*)$"), 2),
    (re.compile(r"^(第[一二三四五六七八九十百千零〇0-9]+条)[、\s]?(.*)$"), 3),
    (re.compile(r"^([一二三四五六七八九十]+、)\s*(.*)$"), 2),
    # 只认多级编号（4.1 / 4.1.1），避免把"1. 立即查看意识"这类步骤误判成标题
    (re.compile(r"^(\d+(?:\.\d+)+)[\s、]+(.*)$"), 3),
)
_ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百千零〇0-9]+条")

# 递归切分的中文友好分隔符：先段落，再句，再分句，最后才按字符兜底
_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", "，", "、", " ", ""]
_MARK_RE = re.compile(r"^#{1,6}\s*")
_TABLE_ROW_RE = re.compile(r"^\s*\|")
_TABLE_SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")


@dataclass
class Chunk:
    """一个切分块（Parent 或 Child）。"""

    chunk_id: str
    parent_id: str | None
    content: str
    metadata: dict
    page_no: int | None = None

    @property
    def char_count(self) -> int:
        return len(self.content)

    def as_record(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "parent_id": self.parent_id,
            "content": self.content,
            "page_no": self.page_no,
            "char_count": self.char_count,
            "metadata": self.metadata,
        }


@dataclass
class SplitResult:
    parents: list[Chunk] = field(default_factory=list)
    children: list[Chunk] = field(default_factory=list)

    def as_records(self) -> dict:
        return {
            "parents": [p.as_record() for p in self.parents],
            "children": [c.as_record() for c in self.children],
        }


@dataclass
class _Section:
    """按 Markdown 标题切出的最小语义单元。"""

    content: str
    headings: dict

    @property
    def size(self) -> int:
        return len(self.content)


class PageIndex:
    """把整篇文本映射到页码，避免用 Chunk 顺序推断页码。

    Chunk 正文与分页文本的空白可能不一致（空行数量、标题里多出的空格），
    因此准备两套索引：先按"折叠空行"精确匹配，失败再退到"去掉所有空白"匹配。
    """

    _BLANKS = re.compile(r"[ \t]*\n[ \t\n]*")
    _WHITESPACE = re.compile(r"\s+")

    def __init__(self, pages: list[ParsedPage]):
        self._spans, self.full = self._build([self._norm(p.text) for p in pages])
        self._spans_ns, self.full_ns = self._build(
            [self._strip(p.text) for p in pages])

    @classmethod
    def _norm(cls, text: str) -> str:
        return cls._BLANKS.sub("\n", text).strip()

    @classmethod
    def _strip(cls, text: str) -> str:
        return cls._WHITESPACE.sub("", text)

    @staticmethod
    def _build(parts: list[str]) -> tuple[list[tuple[int, int, int]], str]:
        spans: list[tuple[int, int, int]] = []
        cursor = 0
        for index, text in enumerate(parts):
            start = cursor
            cursor += len(text) + 2  # 与 "\n\n".join 的长度对齐
            spans.append((start, cursor, index + 1))
        return spans, "\n\n".join(parts)

    @staticmethod
    def _page_at(spans: list[tuple[int, int, int]], index: int) -> int | None:
        for start, end, page_no in spans:
            if start <= index < end:
                return page_no
        return spans[-1][2] if spans else None

    def locate(self, snippet: str) -> int | None:
        if not snippet or not self._spans:
            return None
        index = self.full.find(self._norm(snippet))
        if index >= 0:
            return self._page_at(self._spans, index)
        index = self.full_ns.find(self._strip(snippet))
        if index >= 0:
            return self._page_at(self._spans_ns, index)
        return None


def _as_heading(line: str) -> tuple[int, str, str | None] | None:
    """把中文标题行转成 (层级, 标题, 同行剩余正文)。"""
    for pattern, level in _HEADING_PATTERNS:
        match = pattern.match(line)
        if not match:
            continue
        marker, rest = match.group(1), match.group(2).strip()
        if rest and len(rest) <= _HEADING_TITLE_MAX and not rest.endswith(("。", "；", "：", "！", "？")):
            # 「第五条补贴对象」整体是标题；顿号/冒号后不再加空格，保持「二、现场处置」
            sep = "" if marker.endswith(("、", "：")) else " "
            return level, f"{marker}{sep}{rest}".strip(), None
        # 「第三条国家保障老年人依法享有的权益……」：条款号是标题，其余是正文
        return level, marker, rest or None
    return None


def normalize_headings(text: str) -> str:
    """把中文标题补成 Markdown 标题，便于 MarkdownHeaderTextSplitter 识别层级。

    MinerU（content_list 路线）输出的标题不带 # 标记，直接用 Markdown 切分器会失效，
    所以先做一层归一化。
    """
    lines = text.split("\n")
    out: list[str] = []
    for index, raw in enumerate(lines):
        line = raw.rstrip()
        if not line:
            out.append("")
            continue
        if line.startswith("#") or _META_LABEL_RE.match(line):
            out.append(line)
            continue
        if index == 0:
            # 文档首行为标题
            out.append(f"# {line}")
            continue
        heading = _as_heading(line)
        if heading is None:
            out.append(line)
            continue
        level, title, rest = heading
        out.append(f"{'#' * level} {title}")
        if rest:
            out.append(rest)
    return "\n".join(out)


def _strip_marks(text: str) -> str:
    """去掉 Markdown 标题的 # 标记，保留标题文字（标题信息要留在 Child 里）。"""
    return "\n".join(_MARK_RE.sub("", line) for line in text.split("\n"))


def _table_header(text: str) -> str | None:
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if _TABLE_ROW_RE.match(line) and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            return f"{lines[i]}\n{lines[i + 1]}"
    return None


def _deepest_key(headings: dict) -> str | None:
    for key in ("h3", "h2", "h1"):
        if headings.get(key):
            return key
    return None


class ElderlyDocumentSplitter:
    """父子切分器：Markdown 标题识别层级 + Recursive 控制长度。"""

    def __init__(self, parent_target: int | None = None, parent_max: int | None = None,
                 child_overlap: int | None = None, include_context: bool | None = None,
                 merge_sections: bool | None = None):
        settings = get_settings()
        # 碎片太多时可开启：把同一 Parent 内的相邻小节合并到接近 Child 上限
        # （政策类永远不合并，不同条款不能混在一起）
        self.merge_sections = (
            merge_sections if merge_sections is not None
            else bool(getattr(settings, "CHUNK_MERGE_SECTIONS", False))
        )
        self.parent_target = parent_target or getattr(settings, "CHUNK_PARENT_TARGET", 1200)
        self.parent_max = parent_max or getattr(settings, "CHUNK_PARENT_MAX", 1500)
        self.child_overlap = child_overlap or getattr(settings, "CHUNK_CHILD_OVERLAP", 60)
        self.include_context = (
            include_context if include_context is not None
            else bool(getattr(settings, "CHUNK_INCLUDE_CONTEXT", True))
        )
        self.header_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[("#", "h1"), ("##", "h2"), ("###", "h3")],
            strip_headers=False,
        )
        self._splitters: dict[int, RecursiveCharacterTextSplitter] = {}

    # —— 内部工具 ——
    def _child_splitter(self, chunk_size: int) -> RecursiveCharacterTextSplitter:
        if chunk_size not in self._splitters:
            self._splitters[chunk_size] = RecursiveCharacterTextSplitter(
                chunk_size=chunk_size,
                chunk_overlap=self.child_overlap,
                separators=_SEPARATORS,
                length_function=len,
                keep_separator=True,
            )
        return self._splitters[chunk_size]

    @staticmethod
    def _to_sections(markdown: str) -> list[_Section]:
        docs = MarkdownHeaderTextSplitter(
            headers_to_split_on=[("#", "h1"), ("##", "h2"), ("###", "h3")],
            strip_headers=False,
        ).split_text(markdown)
        sections: list[_Section] = []
        for doc in docs:
            content = doc.page_content.strip()
            if not content:
                continue
            headings = {k: v for k, v in doc.metadata.items()
                        if k in ("h1", "h2", "h3") and v}
            sections.append(_Section(content=content, headings=headings))
        return sections

    def _pack_parents(self, sections: list[_Section]) -> list[list[_Section]]:
        """把相邻章节打包到 1000~1500 字的 Parent。"""
        parents: list[list[_Section]] = []
        current: list[_Section] = []
        size = 0
        for section in sections:
            if current and size + section.size > self.parent_max:
                parents.append(current)
                current, size = [], 0
            current.append(section)
            size += section.size
            if size >= self.parent_target:
                parents.append(current)
                current, size = [], 0
        if current:
            parents.append(current)
        return parents

    def _context_line(self, doc_name: str, headings: dict) -> str | None:
        """生成上下文面包屑：文档名 + 上级标题（不含本块自身标题）。"""
        if not self.include_context:
            return None
        deepest = _deepest_key(headings)
        parts = [doc_name] if doc_name else []
        for key in ("h1", "h2", "h3"):
            value = headings.get(key)
            if value and key != deepest and value != doc_name:
                parts.append(value)
        return "【上下文】" + " > ".join(parts) if parts else None

    def _split_long(self, body: str, child_size: int) -> list[str]:
        """超过上限才递归切；表格被切开时补回表头。"""
        header = _table_header(body)
        pieces = self._child_splitter(child_size).split_text(body)
        if not header:
            return pieces
        fixed = []
        for piece in pieces:
            rows = [l for l in piece.split("\n") if _TABLE_ROW_RE.match(l)]
            if rows and not piece.startswith(header):
                piece = f"{header}\n{piece}"
            fixed.append(piece)
        return fixed

    # —— 主入口 ——
    def split_document(self, loaded: LoadedDocument,
                       force_article: bool = False) -> SplitResult:
        doc_meta = loaded.doc_meta
        doc_id = doc_meta.get("doc_id", "doc")
        doc_name = doc_meta.get("document_name", "")
        ktype = doc_meta.get("knowledge_type", "")
        child_size = CHILD_SIZE_BY_TYPE.get(ktype, DEFAULT_CHILD_SIZE)
        # 条款允许长一些：单条政策/制度不强行截断
        child_max = int(child_size * 1.2)

        markdown = normalize_headings(loaded.document.page_content)
        sections = self._to_sections(markdown)
        if not sections:
            logger.warning("未识别到任何章节结构：%s", doc_id)
            return SplitResult()

        if force_article and not any(
                _ARTICLE_RE.search(s.headings.get("h3", "") or "") for s in sections):
            logger.info("%s 未识别到第X条，按章节结构切分", doc_id)

        page_index = PageIndex(loaded.pages)
        result = SplitResult()
        index = 0
        for p_no, group in enumerate(self._pack_parents(sections), start=1):
            parent_id = f"{doc_id}_P{p_no:03d}"
            parent_body = "\n\n".join(_strip_marks(s.content) for s in group).strip()
            parent_page = page_index.locate(parent_body[:24].strip())
            parent = Chunk(
                chunk_id=parent_id,
                parent_id=None,
                content=parent_body,
                page_no=parent_page,
                metadata=build_chunk_metadata(
                    doc_meta, chunk_id=parent_id, parent_id=None, chunk_index=index,
                    chunk_level="parent", headings=group[0].headings,
                    page_no=parent_page, char_count=len(parent_body)),
            )
            result.parents.append(parent)
            index += 1

            for c_no, section in enumerate(
                    self._build_child_bodies(group, child_size, child_max, ktype), start=1):
                body = section
                content = body
                context = self._context_line(doc_name, group[0].headings)
                if context:
                    content = f"{context}\n{body}"
                page_no = page_index.locate(body[:24].strip())
                chunk_id = f"{parent_id}_C{c_no:03d}"
                child = Chunk(
                    chunk_id=chunk_id,
                    parent_id=parent_id,
                    content=content,
                    page_no=page_no,
                    metadata=build_chunk_metadata(
                        doc_meta, chunk_id=chunk_id, parent_id=parent_id, chunk_index=index,
                        chunk_level="child", headings=self._headings_for(group, body),
                        page_no=page_no, char_count=len(content)),
                )
                result.children.append(child)
                index += 1
        return result

    @staticmethod
    def _headings_for(group: list[_Section], body: str) -> dict:
        """Child 继承它所属章节的标题（用正文首行匹配，找不到就用 Parent 首个章节）。"""
        for section in group:
            if body.startswith(_strip_marks(section.content)[:20]):
                return section.headings
        return group[0].headings

    def _build_child_bodies(self, group: list[_Section], child_size: int,
                            child_max: int, knowledge_type: str = "") -> list[str]:
        """Parent 内生成 Child：优先整节保留，只有过长才递归切。

        merge_sections 打开时会把相邻小节合并到接近上限，但政策类例外——
        不同条款混在一个 Child 里会让"第几条怎么规定的"这类问题检索不准。
        """
        can_merge = self.merge_sections and knowledge_type != "policy"
        bodies: list[str] = []
        buffer: list[str] = []
        buf_size = 0

        def flush() -> None:
            nonlocal buffer, buf_size
            if buffer:
                bodies.append("\n\n".join(buffer))
                buffer, buf_size = [], 0

        for section in group:
            body = _strip_marks(section.content).strip()
            if not body:
                continue
            if len(body) > child_max:
                flush()
                bodies.extend(self._split_long(body, child_size))
                continue
            if can_merge and buffer and buf_size + len(body) + 2 <= child_size:
                buffer.append(body)
                buf_size += len(body) + 2
                continue
            flush()
            buffer, buf_size = [body], len(body)
        flush()
        return bodies


def build_documents(loaded: LoadedDocument) -> Document:
    """兼容 LangChain 习惯：返回携带文档级元数据的 Document。"""
    return Document(page_content=normalize_headings(loaded.document.page_content),
                    metadata=loaded.doc_meta)


def split_by_document_type(loaded: LoadedDocument,
                           splitter: ElderlyDocumentSplitter | None = None) -> SplitResult:
    """按文档类型路由切分策略。"""
    splitter = splitter or ElderlyDocumentSplitter()
    ktype = loaded.doc_meta.get("knowledge_type")
    if ktype == "policy":
        # 政策：优先按"第X条"切分，识别不到条款时内部会退回通用切分
        return splitter.split_document(loaded, force_article=True)
    return splitter.split_document(loaded)
