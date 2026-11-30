"""下载 BGE-Reranker 权重到 models/reranker/bge-reranker-large（约 2.2GB，走 hf-mirror 加速）。

用法：
    python scripts/download_reranker_model.py                    # 默认 BAAI/bge-reranker-large + 镜像
    python scripts/download_reranker_model.py --model BAAI/bge-reranker-base
    python scripts/download_reranker_model.py --no-mirror        # 直连 huggingface.co

支持断点续传：中断后重跑同一条命令即可。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import BASE_DIR, get_settings  # noqa: E402

logger = get_logger(__name__)

# 推理只需要：transformer 权重 + tokenizer
ALLOW_PATTERNS = [
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "sentencepiece.bpe.model",
    "pytorch_model.bin",
    "model.safetensors",
]


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="下载 BGE-Reranker 模型")
    parser.add_argument("--model", default="BAAI/bge-reranker-large", help="HF 仓库名")
    parser.add_argument("--model-dir", help="本地目录，默认取配置 RERANKER_MODEL_DIR")
    parser.add_argument("--no-mirror", action="store_true", help="不使用 hf-mirror 加速")
    args = parser.parse_args()

    if not args.no_mirror:
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    logger.info("HF_ENDPOINT=%s", os.environ.get("HF_ENDPOINT", "官方源"))

    from huggingface_hub import snapshot_download

    target = Path(args.model_dir) if args.model_dir else BASE_DIR / get_settings().RERANKER_MODEL_DIR
    target.mkdir(parents=True, exist_ok=True)

    path = snapshot_download(
        repo_id=args.model,
        local_dir=str(target),
        allow_patterns=ALLOW_PATTERNS,
        max_workers=4,
    )
    logger.info("模型已下载到：%s", path)
    missing = [
        f for f in ("config.json", "tokenizer.json")
        if not (Path(path) / f).exists()
    ]
    if not any((Path(path) / w).exists() for w in ("pytorch_model.bin", "model.safetensors")):
        missing.append("pytorch_model.bin / model.safetensors")
    if missing:
        raise RuntimeError(f"缺少必要文件：{missing}")
    logger.info("BGE-Reranker 就绪，可用 python scripts/search_knowledge.py \"问题\" 验证")


if __name__ == "__main__":
    main()
