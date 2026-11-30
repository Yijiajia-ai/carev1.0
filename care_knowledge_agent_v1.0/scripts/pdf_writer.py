"""把文档规格渲染为中文 PDF。

要点：
- 嵌入系统 TrueType 中文字体（微软雅黑），保证 PDF 带可抽取的文本层，不是扫描图片。
- 段落样式使用 wordWrap="CJK"，避免中文长句不换行。
- 标题层级（H1/H2）在文本中保留，供后续按标题层级切分。
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

FONT_DIR = Path("C:/Windows/Fonts")
FONT_REGULAR = "MSYH"
FONT_BOLD = "MSYHBD"


def register_fonts() -> None:
    """注册中文字体（幂等）。"""
    if FONT_REGULAR not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(
            TTFont(FONT_REGULAR, str(FONT_DIR / "msyh.ttc"), subfontIndex=0)
        )
    if FONT_BOLD not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(
            TTFont(FONT_BOLD, str(FONT_DIR / "msyhbd.ttc"), subfontIndex=0)
        )


def _styles() -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle(
            "title", fontName=FONT_BOLD, fontSize=18, leading=26,
            wordWrap="CJK", alignment=TA_LEFT, spaceAfter=6,
        ),
        "meta": ParagraphStyle(
            "meta", fontName=FONT_REGULAR, fontSize=9, leading=15,
            wordWrap="CJK", textColor=colors.HexColor("#555555"), spaceAfter=2,
        ),
        "heading": ParagraphStyle(
            "heading", fontName=FONT_BOLD, fontSize=13, leading=21,
            wordWrap="CJK", spaceBefore=10, spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "body", fontName=FONT_REGULAR, fontSize=11, leading=20,
            wordWrap="CJK", firstLineIndent=22, spaceAfter=6,
        ),
    }


def render_pdf(spec: dict, out_path: Path) -> Path:
    """将 DOC_SPECS 中的一项渲染为 PDF。"""
    register_fonts()
    styles = _styles()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = SimpleDocTemplate(
        str(out_path),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=spec["document_name"],
        author=spec.get("org_id", "org_001"),
    )

    story = [Paragraph(spec["document_name"], styles["title"])]
    meta_lines = [
        f"文件编号：{spec['doc_id']}",
        f"知识分类：{spec['knowledge_type']} / {spec['sub_type']}",
        f"文件类型：{spec['document_type']}",
        f"适用角色：{'、'.join(spec['applicable_role'])}",
        f"权限等级：{spec['permission_level']}",
        f"适用地区：{spec['region']}",
        f"发布日期：{spec['publish_date']}　　版本：{spec['version']}",
    ]
    for line in meta_lines:
        story.append(Paragraph(line, styles["meta"]))
    story.append(Spacer(1, 6))

    for heading, body in spec["sections"]:
        story.append(Paragraph(heading, styles["heading"]))
        story.append(Paragraph(body, styles["body"]))

    doc.build(story)
    return out_path
