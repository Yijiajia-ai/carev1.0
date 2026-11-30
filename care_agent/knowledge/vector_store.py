"""向量知识库：语义检索的存储与检索实现。

PDF 技术栈建议 SentenceTransformers + 向量数据库。这里的做法：
- Embedder 抽象出 encode 接口，默认提供**零依赖**的 CharNgramEmbedder
  （中文字符 bigram 哈希 → 稀疏向量 → 余弦相似度），
  保证没有 GPU / 没装模型时也能跑通检索链路；
- 生产环境把 embedder 换成 SentenceTransformersEmbedder，
  把 store 换成 Faiss / Milvus，接口不变。

这是"骨架优先"的典型取舍：先保证链路通，再替换实现。
"""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from ..config import settings
from ..schemas.common import Source


# ---------------------------------------------------------------------------
# 文档切块
# ---------------------------------------------------------------------------
class Chunk:
    """知识库的最小检索单元。meta 里带来源、类型、适用场景。"""

    def __init__(self, chunk_id: str, text: str, doc_id: str, title: str,
                 doc_type: str, applicable_scene: str = "",
                 need_human: bool = False, page: Optional[int] = None):
        self.chunk_id = chunk_id
        self.text = text
        self.doc_id = doc_id
        self.title = title
        self.doc_type = doc_type
        self.applicable_scene = applicable_scene
        self.need_human = need_human
        self.page = page

    def to_source(self, score: float = 0.0) -> Source:
        return Source(
            doc_id=self.doc_id,
            title=self.title,
            doc_type=self.doc_type,
            snippet=self.text[:120],
            score=round(score, 4),
            page=self.page,
        )

    def __repr__(self) -> str:  # 便于调试
        return f"<Chunk {self.chunk_id} {self.doc_type} {self.title}>"


# ---------------------------------------------------------------------------
# 向量化
# ---------------------------------------------------------------------------
class Embedder(ABC):
    """向量化抽象。

    mode 决定 MemoryVectorStore 的打分策略：
    - sparse：词袋/字符 n-gram 稀疏向量，用 BM25 打分（对标"关键词检索"）
    - dense：语义稠密向量，用余弦相似度打分（对标"语义检索"）
    """

    mode: str = "sparse"

    @abstractmethod
    def encode(self, texts: Sequence[str]) -> List[Dict[str, float]]: ...


_CJK = re.compile(r"[\u4e00-\u9fa5]")
_WORD = re.compile(r"[a-zA-Z0-9_]+")

# 口语疑问词不参与匹配，否则"怎么办"这类词会把不相关的短片段抬上来
_STOP_PHRASES = [
    "怎么办", "怎么处理", "如何处理", "该怎么", "怎么", "如何", "什么",
    "是否", "能不能", "能否", "可以", "请问", "一下", "帮我", "吗", "呢",
]


def _tokenize(text: str) -> List[str]:
    """中文按字符 bigram，英文/数字按词。无需分词库。"""
    text = text.lower()
    for p in _STOP_PHRASES:
        text = text.replace(p, " ")
    tokens: List[str] = _WORD.findall(text)
    for seg in re.split(r"[\s\W]+", text):
        chars = _CJK.findall(seg)
        tokens.extend("".join(chars[i:i + 2]) for i in range(len(chars) - 1))
        tokens.extend(chars)
    return tokens


class CharNgramEmbedder(Embedder):
    """零依赖稀疏向量化。只为跑通链路与做关键词级召回，不追求语义泛化。"""

    def encode(self, texts: Sequence[str]) -> List[Dict[str, float]]:
        vectors: List[Dict[str, float]] = []
        for t in texts:
            counter = Counter(_tokenize(t))
            norm = math.sqrt(sum(v * v for v in counter.values())) or 1.0
            vectors.append({k: v / norm for k, v in counter.items()})
        return vectors


class SentenceTransformersEmbedder(Embedder):
    """生产用：pip install sentence-transformers。

    延迟导入，未安装时不影响其它模块。
    """

    mode = "dense"

    def __init__(self, model_name: str | None = None):
        from sentence_transformers import SentenceTransformer  # noqa: F401
        self._model = SentenceTransformer(model_name or settings.vector.embedding_model)

    def encode(self, texts: Sequence[str]) -> List[Dict[str, float]]:
        vecs = self._model.encode(list(texts), normalize_embeddings=True)
        return [{str(i): float(v) for i, v in enumerate(vec) if v}
                for vec in vecs]


def build_embedder() -> Embedder:
    try:
        return SentenceTransformersEmbedder()
    except Exception:
        # 未安装模型时静默降级，保证服务可用
        return CharNgramEmbedder()


# ---------------------------------------------------------------------------
# 向量库
# ---------------------------------------------------------------------------
def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


class VectorStore(ABC):
    @abstractmethod
    def add(self, chunks: List[Chunk]) -> int: ...

    @abstractmethod
    def search(self, query: str, top_k: int = 5,
               filters: Optional[List[str]] = None,
               doc_type: Optional[str] = None) -> List[Tuple[Chunk, float]]: ...


class MemoryVectorStore(VectorStore):
    """内存向量库。适合 MVP 与单机部署，重启需重建索引。

    打分策略二选一（由 embedder.mode 决定）：
    - sparse → BM25：词袋向量本质是关键词匹配，BM25 对长文档不会像余弦那样被稀释；
    - dense  → 余弦相似度：语义检索，阈值才真正有意义。
    """

    K1 = 1.5
    B = 0.75

    def __init__(self, embedder: Optional[Embedder] = None):
        self.embedder = embedder or build_embedder()
        self._chunks: List[Chunk] = []
        self._vectors: List[Dict[str, float]] = []
        self._doc_tokens: List[Counter] = []
        self._doc_len: List[int] = []
        self._title_tokens: List[Counter] = []
        self._df: Counter = Counter()

    def add(self, chunks: List[Chunk]) -> int:
        if not chunks:
            return 0
        self._chunks.extend(chunks)
        self._vectors.extend(self.embedder.encode([c.text for c in chunks]))
        for c in chunks:
            tokens = Counter(_tokenize(c.text))
            self._doc_tokens.append(tokens)
            self._doc_len.append(sum(tokens.values()))
            # 标题/类型/适用场景单独存一份，用于命中加权
            self._title_tokens.append(
                Counter(_tokenize(f"{c.doc_type}{c.title}{c.applicable_scene}")))
            for t in tokens:
                self._df[t] += 1
        return len(chunks)

    # -- 打分 -------------------------------------------------------------
    def _bm25(self, query_tokens: List[str], idx: int) -> float:
        n = len(self._chunks)
        avgdl = (sum(self._doc_len) / n) or 1.0
        tokens = self._doc_tokens[idx]
        dl = self._doc_len[idx] or 1
        score = 0.0
        for q in query_tokens:
            df = self._df.get(q, 0)
            if not df:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            tf = tokens.get(q, 0)
            if not tf:
                continue
            score += idf * (tf * (self.K1 + 1)) / (
                tf + self.K1 * (1 - self.B + self.B * dl / avgdl)
            )
        return score

    def search(self, query: str, top_k: int = 5,
               filters: Optional[List[str]] = None,
               doc_type: Optional[str] = None) -> List[Tuple[Chunk, float]]:
        if not self._chunks:
            return []

        qv = self.embedder.encode([query])[0]
        q_tokens = _tokenize(query)
        dense = self.embedder.mode == "dense"

        candidates: List[Tuple[Chunk, float]] = []
        for i, chunk in enumerate(self._chunks):
            # filters 命中「文档类型 / 标题 / 适用场景」任一即视为通过，
            # 对齐 PDF 示例中 filters: ["跌倒处置","应急预案","护理SOP"] 的用法
            if filters:
                hay = f"{chunk.doc_type}{chunk.title}{chunk.applicable_scene}{chunk.text[:40]}"
                if not any(f in hay for f in filters):
                    continue
            if doc_type and chunk.doc_type != doc_type:
                continue
            raw = _cosine(qv, self._vectors[i]) if dense else self._bm25(q_tokens, i)
            if raw > 0 and not dense:
                # 标题/类型/适用场景命中加权：让"高血压"优先落到《高血压应急预案》，
                # 而不是正文里恰好提到"血压异常"的活动规则。
                # 命中多个主词时权重更高（最多 2.5 倍）。
                tt = self._title_tokens[i]
                hits = sum(1 for q in set(q_tokens) if len(q) > 1 and tt.get(q))
                if hits:
                    raw *= 1 + 1.5 * min(hits, 3) / 3
            if raw > 0:
                candidates.append((chunk, raw))

        if not candidates:
            return []

        # 稀疏模式下原始 BM25 分值无固定量纲，归一到 0~1 便于统一阈值判断
        if not dense:
            top = max(s for _, s in candidates)
            candidates = [(c, s / top) for c, s in candidates]

        scored = [(c, s) for c, s in candidates
                  if s >= settings.vector.score_threshold]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]


class VectorKnowledgeBase:
    """知识库门面：负责加载文档、对外只暴露 retrieve。

    上层（knowledge_retriever 节点）只依赖这个类，
    换 FAISS / Milvus 时只改 _build_store。
    """

    def __init__(self) -> None:
        self.store: VectorStore = MemoryVectorStore()
        self._loaded = False

    def load_directory(self, path: str) -> int:
        from .ingestion import load_docs_from_dir  # 避免循环导入
        chunks = load_docs_from_dir(path)
        n = self.store.add(chunks)
        self._loaded = n > 0
        return n

    def retrieve(self, query: str, top_k: int = 5,
                 filters: Optional[List[str]] = None,
                 doc_type: Optional[str] = None) -> List[Tuple[Chunk, float]]:
        if not self._loaded:
            # 懒加载：首次检索时自动灌入内置文档
            from .ingestion import default_docs_path
            self.load_directory(default_docs_path())
        return self.store.search(query, top_k=top_k, filters=filters, doc_type=doc_type)


knowledge_base = VectorKnowledgeBase()
