"""BGE-Reranker 精排：交叉编码器（Cross-Encoder）对「问题-候选」逐对打分。

定位：
    召回（Dense 语义 + Sparse 关键词，RRF 融合）负责「快 + 全」；
    精排负责「准」——把问题和候选文本拼在一起过一遍模型，直接输出相关性分数。

代价：Cross-Encoder 不能像向量那样提前算好，只能在线上跑推理，
所以只对 RRF 后的少量候选（默认 20 条）打分，不做全库精排。

模型：BAAI/bge-reranker-large（xlm-roberta-large，单标签回归），
输出 logits 经 sigmoid 映射到 0~1，越大越相关。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from app.config.logging import get_logger
from app.config.settings import BASE_DIR, get_settings

logger = get_logger(__name__)

WEIGHT_FILES = ("pytorch_model.bin", "model.safetensors")


def resolve_reranker_path() -> str:
    """优先用本地 models/ 下的权重，没下载则退回 HF 仓库名（需联网）。"""
    settings = get_settings()
    local = Path(settings.RERANKER_MODEL_DIR)
    if not local.is_absolute():
        local = BASE_DIR / local
    if (local / "config.json").exists() and any((local / w).exists() for w in WEIGHT_FILES):
        return str(local)
    logger.warning("本地未找到权重 %s，改用在线仓库 %s", local, settings.RERANKER_MODEL)
    return settings.RERANKER_MODEL


class BGEReranker:
    """BGE-Reranker 封装：单例懒加载，批量打分。"""

    def __init__(self, model_path: str | None = None, device: str | None = None,
                 max_length: int | None = None, batch_size: int | None = None,
                 use_fp16: bool | None = None):
        settings = get_settings()
        self.model_path = model_path or resolve_reranker_path()
        self.max_length = max_length or settings.RERANKER_MAX_LENGTH
        self.batch_size = batch_size or settings.RERANKER_BATCH_SIZE
        self.use_fp16 = use_fp16 if use_fp16 is not None else settings.RERANKER_USE_FP16
        self.device = device or settings.RERANKER_DEVICE
        self._tokenizer = None
        self._model = None

    # ------------------------------------------------------------------ 加载

    def _load(self) -> None:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        logger.info("加载 BGE-Reranker：%s（device=%s, fp16=%s）",
                    self.model_path, device, self.use_fp16)
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_path)
        self._model = AutoModelForSequenceClassification.from_pretrained(self.model_path)
        if self.use_fp16 and device.startswith("cuda"):
            self._model = self._model.half()
        self._model.eval()
        self._model.to(device)
        self.device = device

    @property
    def tokenizer(self):
        if self._tokenizer is None:
            self._load()
        return self._tokenizer

    @property
    def model(self):
        if self._model is None:
            self._load()
        return self._model

    # ------------------------------------------------------------------ 打分

    def score(self, query: str, documents: list[str] | str) -> list[float]:
        """给「问题-文档」对打分，返回 0~1 的相关性分数（与输入顺序一致）。"""
        if isinstance(documents, str):
            documents = [documents]
        docs = [d.strip() for d in documents]
        if not docs:
            return []

        import torch

        pairs = [[query.strip(), d] for d in docs]
        scores: list[float] = []
        for start in range(0, len(pairs), self.batch_size):
            batch = pairs[start:start + self.batch_size]
            encoded = self.tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=self.max_length,
                return_tensors="pt",
            ).to(self.model.device)
            with torch.no_grad():
                logits = self.model(**encoded, return_dict=True).logits
            values = logits.view(-1).float()
            scores.extend(torch.sigmoid(values).cpu().tolist())
        return [round(s, 6) for s in scores]

    def rerank(self, query: str, documents: list[str],
               top_k: int | None = None) -> list[tuple[int, float]]:
        """按相关性降序返回 [(原下标, 分数)]，top_k 为空则返回全部。"""
        scores = self.score(query, documents)
        ranked = sorted(enumerate(scores), key=lambda kv: kv[1], reverse=True)
        return ranked[:top_k] if top_k else ranked


@lru_cache
def get_reranker() -> BGEReranker:
    return BGEReranker()
