"""下载 MinerU 所需模型权重到 models/mineru。

MinerU 1.x 不会自动下载模型，必须先把权重放到本地目录，并在配置里指明：
    models-dir              <models>/mineru
        Layout/YOLO/doclayout_yolo_docstructbench_imgsz1280_2501.pt   版面分析（必需）
        OCR/paddleocr_torch/*.pth                                      OCR（必需，初始化时会加载）
        MFD/YOLO/yolo_v8_ft.pt                                         公式检测（可选）
    layoutreader-model-dir  <models>/layoutreader                      阅读顺序模型（必需）

用法：
    python scripts/download_mineru_models.py            # 必需模型
    python scripts/download_mineru_models.py --full     # 额外下载公式检测模型
国内网络依次尝试 hf-mirror、modelscope、huggingface 官方源。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from app.config.logging import get_logger, setup_logging  # noqa: E402

logger = get_logger(__name__)

MODELS_DIR = ROOT / "models" / "mineru"
LAYOUTREADER_DIR = ROOT / "models" / "layoutreader"
MIRRORS = [
    "https://hf-mirror.com/{repo}/resolve/main/{path}",
    "https://www.modelscope.cn/models/{repo}/resolve/master/{path}",
    "https://huggingface.co/{repo}/resolve/main/{path}",
]

# (仓库, 仓库内路径, 本地保存路径)
BASE_PLAN = [
    ("opendatalab/PDF-Extract-Kit-1.0",
     "models/Layout/YOLO/doclayout_yolo_docstructbench_imgsz1280_2501.pt",
     MODELS_DIR / "Layout" / "YOLO" / "doclayout_yolo_docstructbench_imgsz1280_2501.pt"),
    ("opendatalab/PDF-Extract-Kit-1.0",
     "models/OCR/paddleocr_torch/ch_PP-OCRv5_rec_infer.pth",
     MODELS_DIR / "OCR" / "paddleocr_torch" / "ch_PP-OCRv5_rec_infer.pth"),
    ("opendatalab/PDF-Extract-Kit-1.0",
     "models/OCR/paddleocr_torch/Multilingual_PP-OCRv3_det_infer.pth",
     MODELS_DIR / "OCR" / "paddleocr_torch" / "Multilingual_PP-OCRv3_det_infer.pth"),
    ("hantian/layoutreader", "config.json", LAYOUTREADER_DIR / "config.json"),
    ("hantian/layoutreader", "model.safetensors", LAYOUTREADER_DIR / "model.safetensors"),
]
OPTIONAL_PLAN = [
    ("opendatalab/PDF-Extract-Kit-1.0", "models/MFD/YOLO/yolo_v8_ft.pt",
     MODELS_DIR / "MFD" / "YOLO" / "yolo_v8_ft.pt"),
]
# CPU 默认语言 ch_lite 找的是 ch_PP-OCRv3_det_infer.pth，官方仓库无同名文件，
# 用架构相同的 Multilingual_PP-OCRv3_det_infer.pth 复制一份补齐（arch 配置里两个名字都有）
ALIASES = [
    (MODELS_DIR / "OCR" / "paddleocr_torch" / "Multilingual_PP-OCRv3_det_infer.pth",
     MODELS_DIR / "OCR" / "paddleocr_torch" / "ch_PP-OCRv3_det_infer.pth"),
]


def _fetch(repo: str, remote_path: str, target: Path) -> None:
    """按镜像顺序下载单个文件。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    for template in MIRRORS:
        url = template.format(repo=repo, path=remote_path)
        try:
            with requests.get(url, stream=True, timeout=(10, 60)) as resp:
                if resp.status_code != 200:
                    logger.warning("不可用（%s）：%s", resp.status_code, url)
                    continue
                total = int(resp.headers.get("Content-Length", 0))
                logger.info("下载 %s（%.1f MB）", remote_path, total / 1e6)
                downloaded = 0
                with tmp.open("wb") as f:
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        f.write(chunk)
                        downloaded += len(chunk)
                tmp.replace(target)
                logger.info("完成：%s（%.1f MB）", target, downloaded / 1e6)
                return
        except Exception as exc:
            logger.warning("下载失败 %s：%s", url, exc)
        finally:
            if tmp.exists():
                tmp.unlink()
    raise RuntimeError(f"所有镜像均无法下载：{repo}/{remote_path}")


def download(plan: list[tuple[str, str, Path]]) -> None:
    for repo, remote_path, target in plan:
        if target.exists():
            logger.info("已存在，跳过：%s（%.1f MB）", target.name, target.stat().st_size / 1e6)
            continue
        _fetch(repo, remote_path, target)

    for src, dst in ALIASES:
        if src.exists() and not dst.exists():
            dst.write_bytes(src.read_bytes())
            logger.info("生成别名：%s -> %s", dst.name, src.name)


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="下载 MinerU 模型权重")
    parser.add_argument("--full", action="store_true", help="额外下载公式检测模型")
    args = parser.parse_args()

    download(BASE_PLAN + (OPTIONAL_PLAN if args.full else []))
    logger.info("模型目录：%s / %s", MODELS_DIR.as_posix(), LAYOUTREADER_DIR.as_posix())


if __name__ == "__main__":
    main()
