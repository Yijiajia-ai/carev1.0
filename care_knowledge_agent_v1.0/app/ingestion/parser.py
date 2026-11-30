"""PDF 解析器。

首选 MinerU（magic-pdf）：通过 CLI 调用，输出 Markdown + content_list.json，
能保留标题层级、表格结构，并可回溯页码；扫描件走 OCR 模式。

MinerU 不可用时自动降级为 pypdf（仅文本抽取，无表格与版面信息），
保证流水线随时可跑；装好 MinerU 后无需改代码，配置 DOC_PARSER=mineru 即生效。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from app.config.logging import get_logger
from app.config.settings import BASE_DIR, get_settings

logger = get_logger(__name__)


@dataclass
class ParsedPage:
    page_no: int
    text: str


@dataclass
class ParsedDocument:
    source: str
    parser: str
    pages: list[ParsedPage]
    raw_dir: str | None = None
    extra: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text.strip())


class BaseParser(ABC):
    name = "base"

    @abstractmethod
    def parse(self, pdf_path: Path, raw_dir: Path) -> ParsedDocument:
        ...


def _build_env() -> dict:
    """生成 MinerU 运行时配置并注入环境变量。

    MinerU 1.x 从 MINERU_TOOLS_CONFIG_JSON 指向的文件读取配置；models-dir 必须是绝对路径，
    因此用 config/mineru.json 作模板，补上模型目录后写成 *.local.json（已 gitignore）。
    """
    import os

    settings = get_settings()
    env = os.environ.copy()

    template = Path(settings.MINERU_CONFIG_FILE)
    if not template.is_absolute():
        template = BASE_DIR / template
    if template.exists():
        models_dir = Path(settings.MINERU_MODELS_DIR)
        if not models_dir.is_absolute():
            models_dir = BASE_DIR / models_dir
        layoutreader_dir = BASE_DIR / "models" / "layoutreader"
        config = json.loads(template.read_text(encoding="utf-8"))
        config["models-dir"] = str(models_dir)
        config["layoutreader-model-dir"] = str(layoutreader_dir)
        local_config = template.with_name(f"{template.stem}.local.json")
        local_config.write_text(json.dumps(config, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        env["MINERU_TOOLS_CONFIG_JSON"] = str(local_config)
    return env


class MineruParser(BaseParser):
    """调用 MinerU CLI：magic-pdf -p <pdf> -o <outdir> -m auto。"""

    name = "mineru"

    def __init__(self) -> None:
        settings = get_settings()
        self.bin = self._resolve_bin(settings.MINERU_BIN)
        self.method = settings.MINERU_METHOD
        self.timeout = settings.MINERU_TIMEOUT

    @staticmethod
    def _resolve_bin(preferred: str) -> str:
        """定位 MinerU 可执行文件。

        pip 在 Windows 上把 magic-pdf.exe 装到 <python>/Scripts，而该目录常不在 PATH，
        因此除 shutil.which 外，还要到 sys.prefix/Scripts 下找一遍。
        """
        candidates = [preferred, "magic-pdf", "mineru"]
        for candidate in candidates:
            if Path(candidate).is_absolute() and Path(candidate).exists():
                return candidate
            found = shutil.which(candidate)
            if found:
                return found
        scripts_dir = Path(sys.prefix) / "Scripts"
        for candidate in candidates:
            for exe in (f"{candidate}.exe", candidate):
                target = scripts_dir / exe
                if target.exists():
                    return str(target)
        raise RuntimeError(
            "未找到 MinerU 命令，请先安装：pip install \"magic-pdf[full]\""
        )

    def parse(self, pdf_path: Path, raw_dir: Path) -> ParsedDocument:
        raw_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self.bin, "-p", str(pdf_path), "-o", str(raw_dir), "-m", self.method]
        env = _build_env()
        logger.info("MinerU 解析：%s（%s）", pdf_path.name, self.method)
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env,
                              encoding="utf-8", errors="ignore", timeout=self.timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"MinerU 解析失败 {pdf_path.name}: {proc.stderr[-500:]}")

        pages = self._pages_from_content_list(raw_dir) or self._pages_from_markdown(raw_dir)
        if not pages:
            raise RuntimeError(f"MinerU 未产出可解析文本：{pdf_path.name}")
        return ParsedDocument(source=str(pdf_path), parser=self.name, pages=pages,
                              raw_dir=str(raw_dir), extra={"method": self.method})

    @staticmethod
    def _pages_from_content_list(raw_dir: Path) -> list[ParsedPage]:
        """content_list.json 带 page_idx，用它还原页码归属。"""
        candidates = sorted(raw_dir.rglob("*_content_list.json"))
        if not candidates:
            return []
        items = json.loads(candidates[0].read_text(encoding="utf-8"))
        buckets: dict[int, list[str]] = {}
        for item in items:
            page_idx = int(item.get("page_idx", 0))
            text = (item.get("text") or item.get("md") or "").strip()
            if text:
                buckets.setdefault(page_idx, []).append(text)
        return [ParsedPage(page_no=k + 1, text="\n".join(v))
                for k, v in sorted(buckets.items())]

    @staticmethod
    def _pages_from_markdown(raw_dir: Path) -> list[ParsedPage]:
        md_files = sorted(raw_dir.rglob("*.md"))
        if not md_files:
            return []
        text = md_files[0].read_text(encoding="utf-8")
        return [ParsedPage(page_no=1, text=text)]


class PypdfParser(BaseParser):
    """降级解析器：逐页抽取文本，无表格与版面信息。"""

    name = "pypdf"

    def parse(self, pdf_path: Path, raw_dir: Path) -> ParsedDocument:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        pages = [ParsedPage(page_no=i + 1, text=(page.extract_text() or ""))
                 for i, page in enumerate(reader.pages)]
        return ParsedDocument(source=str(pdf_path), parser=self.name, pages=pages)


def pages_from_existing(raw_dir: Path) -> list[ParsedPage]:
    """从已有的 MinerU 产物直接还原分页文本，用于重跑清洗而不重复跑模型。"""
    if not raw_dir.exists():
        return []
    return (MineruParser._pages_from_content_list(raw_dir)
            or MineruParser._pages_from_markdown(raw_dir))


def get_parser(name: str | None = None) -> BaseParser:
    """按配置选择解析器；MinerU 不可用时降级为 pypdf。"""
    settings = get_settings()
    wanted = (name or settings.DOC_PARSER).lower()
    if wanted == "pypdf":
        return PypdfParser()
    try:
        return MineruParser()
    except Exception as exc:  # 命令缺失或依赖不全
        logger.warning("MinerU 不可用（%s），降级使用 pypdf", exc)
        return PypdfParser()
