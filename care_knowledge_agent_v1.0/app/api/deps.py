"""接口依赖：检索器 / 大模型客户端的单例与预热。

模型加载很重（BGE-M3 约 2.2GB + Reranker 约 2.1GB），
所以用 lru_cache 保证进程内只加载一次，并在启动时可选预热，
避免第一个请求等二三十秒。
"""
from __future__ import annotations

from functools import lru_cache

from app.config.logging import get_logger
from app.config.settings import BASE_DIR, get_settings
from app.retrieval.reranker import WEIGHT_FILES
from app.retrieval.retriever import KnowledgeRetriever

logger = get_logger(__name__)

EMBEDDING_WEIGHT_FILES = ("pytorch_model.bin", "model.safetensors")


@lru_cache
def get_retriever() -> KnowledgeRetriever:
    return KnowledgeRetriever()


def model_ready(directory: str, weight_files: tuple[str, ...]) -> tuple[bool, str]:
    """判断本地权重是否就位，返回 (是否就绪, 说明)。"""
    path = BASE_DIR / directory
    if not path.exists():
        return False, f"目录不存在：{path}"
    if not (path / "config.json").exists():
        return False, f"缺少 config.json：{path}"
    if not any((path / name).exists() for name in weight_files):
        return False, f"缺少权重文件（{' / '.join(weight_files)}）：{path}"
    return True, str(path)


def warmup() -> dict:
    """启动预热：加载检索链路涉及的模型，失败不阻断启动。"""
    settings = get_settings()
    result: dict[str, str] = {}
    if not settings.API_WARMUP:
        return {"warmup": "skipped"}

    try:
        get_retriever().embedder.model  # 触发 BGE-M3 加载
        result["embedding"] = "loaded"
    except Exception as exc:  # noqa: BLE001
        result["embedding"] = f"failed: {exc}"
        logger.warning("BGE-M3 预热失败：%s", exc)

    ready, info = model_ready(settings.RERANKER_MODEL_DIR, WEIGHT_FILES)
    if ready and settings.RETRIEVAL_USE_RERANKER:
        try:
            get_retriever().reranker
            result["reranker"] = "loaded"
        except Exception as exc:  # noqa: BLE001
            result["reranker"] = f"failed: {exc}"
            logger.warning("Reranker 预热失败：%s", exc)
    else:
        result["reranker"] = "skipped: " + info
    return result
