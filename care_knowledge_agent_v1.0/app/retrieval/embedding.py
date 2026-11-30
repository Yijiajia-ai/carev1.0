"""BGE-M3 向量化：Dense（1024 维）+ Sparse（词权重）。

- Dense -> Milvus FLOAT_VECTOR / COSINE，负责语义召回。
- Sparse -> Milvus SPARSE_FLOAT_VECTOR / IP，负责关键词、专名、条款号召回
  （"第十条""压疮""交接班"这类词，纯语义向量容易漏）。
  稀疏向量的 key 是 tokenizer 的 token id，与 FlagEmbedding 输出保持一致。
- 模型约 2.2GB，用单例懒加载，避免重复载入。
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config.logging import get_logger
from app.config.settings import BASE_DIR, get_settings

logger = get_logger(__name__)


def resolve_model_path() -> str:
    """优先用本地 models/ 下的权重，没下载则退回 HF 仓库名（需联网）。"""
    settings = get_settings()
    local = Path(settings.EMBEDDING_MODEL_DIR)
    if not local.is_absolute():
        local = BASE_DIR / local
    if (local / "config.json").exists() and (
            (local / "pytorch_model.bin").exists()
            or (local / "model.safetensors").exists()):
        return str(local)
    logger.warning("本地未找到权重 %s，改用在线仓库 %s", local, settings.EMBEDDING_MODEL)
    return settings.EMBEDDING_MODEL


@dataclass
class EmbeddingResult:
    """一批文本的向量结果。"""

    dense: list[list[float]]
    sparse: list[dict[int, float]]


class BGEM3Embedder:
    """BGE-M3 封装：批量编码文档 / 单条编码查询。"""

    def __init__(self, model_path: str | None = None, device: str | None = None,
                 max_length: int | None = None, batch_size: int | None = None,
                 use_fp16: bool | None = None):
        settings = get_settings()
        self.model_path = model_path or resolve_model_path()
        self.max_length = max_length or settings.EMBEDDING_MAX_LENGTH
        self.batch_size = batch_size or settings.EMBED_BATCH_SIZE
        self.use_fp16 = use_fp16 if use_fp16 is not None else settings.EMBEDDING_USE_FP16
        self.device = device or settings.EMBEDDING_DEVICE
        self._model = None

    @property
    def model(self):
        if self._model is None:
            import torch
            from FlagEmbedding import BGEM3FlagModel

            device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
            logger.info("加载 BGE-M3：%s（device=%s, fp16=%s）",
                        self.model_path, device, self.use_fp16)
            self._model = BGEM3FlagModel(
                self.model_path,
                use_fp16=self.use_fp16 and device.startswith("cuda"),
                devices=[device] if device else None,
            )
        return self._model

    def encode(self, texts: list[str] | str) -> EmbeddingResult:
        if isinstance(texts, str):
            texts = [texts]
        texts = [t.strip() for t in texts if t and t.strip()]
        if not texts:
            return EmbeddingResult(dense=[], sparse=[])

        output = self.model.encode(
            texts,
            batch_size=self.batch_size,
            max_length=self.max_length,
            return_dense=True,
            return_sparse=True,
            return_colbert_vecs=False,
        )
        dense = np.asarray(output["dense_vecs"], dtype=np.float32)
        sparse = [
            {int(token_id): round(float(weight), 4) for token_id, weight in weights.items()
             if float(weight) > 0}
            for weights in output["lexical_weights"]
        ]
        return EmbeddingResult(dense=dense.tolist(), sparse=sparse)

    def encode_documents(self, texts: list[str]) -> EmbeddingResult:
        return self.encode(texts)

    def encode_query(self, text: str) -> tuple[list[float], dict[int, float]]:
        """返回 (dense, sparse)，供 Milvus 双路检索。"""
        result = self.encode([text])
        return result.dense[0], result.sparse[0]


@lru_cache
def get_embedder() -> BGEM3Embedder:
    return BGEM3Embedder()
