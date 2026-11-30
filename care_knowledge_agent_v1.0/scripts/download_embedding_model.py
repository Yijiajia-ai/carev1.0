"""下载 BGE-M3 权重到 models/bge-m3（约 2.2GB，走 hf-mirror 加速）。

用法：
    python scripts/download_embedding_model.py                 # 默认 BAAI/bge-m3 + 镜像
    python scripts/download_embedding_model.py --no-mirror     # 直连 huggingface.co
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

# 推理只需要这些文件：transformer 权重 + tokenizer + M3 的稀疏/ColBERT 头
ALLOW_PATTERNS = [
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "sentencepiece.bpe.model",
    "pytorch_model.bin",
    "sparse_linear.pt",
    "colbert_linear.pt",
    "modules.json",
    "sentence_bert_config.json",
    "1_Pooling/config.json",
]


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="下载 BGE-M3 模型")
    parser.add_argument("--model", default="BAAI/bge-m3", help="HF 仓库名")
    parser.add_argument("--model-dir", help="本地目录，默认取配置 EMBEDDING_MODEL_DIR")
    parser.add_argument("--no-mirror", action="store_true", help="不使用 hf-mirror 加速")
    args = parser.parse_args()

    if not args.no_mirror:
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    logger.info("HF_ENDPOINT=%s", os.environ.get("HF_ENDPOINT", "官方源"))

    from huggingface_hub import snapshot_download

    target = Path(args.model_dir) if args.model_dir else BASE_DIR / get_settings().EMBEDDING_MODEL_DIR
    target.mkdir(parents=True, exist_ok=True)

    path = snapshot_download(
        repo_id=args.model,
        local_dir=str(target),
        allow_patterns=ALLOW_PATTERNS,
        max_workers=4,
    )
    logger.info("模型已下载到：%s", path)
    missing = [f for f in ("pytorch_model.bin", "sparse_linear.pt", "tokenizer.json")
               if not (Path(path) / f).exists()]
    if missing:
        raise RuntimeError(f"缺少必要文件：{missing}")
    logger.info("BGE-M3 就绪，可用 python scripts/build_index.py 建库")


if __name__ == "__main__":
    main()
