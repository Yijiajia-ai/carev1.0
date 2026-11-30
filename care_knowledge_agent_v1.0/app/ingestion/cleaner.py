"""文档清洗。

主要解决 PDF 抽取带来的两类噪声：
1. 排版硬换行：中文行尾无终止标点时与下一行合并，避免切出语义不完整的 Chunk。
2. 多余空白与页眉页脚类碎片。

合并策略必须"保守"：标题、条款号、元信息标签绝不能被并进正文，
否则后续按标题层级/条款切分时会完全失效。
"""
from __future__ import annotations

import re

from app.ingestion.parser import ParsedPage

# 行尾出现这些标点，说明此处是自然断句，不合并
SENTENCE_ENDINGS = "。！？；：）”』】》….!?;:)"
# 列表项、标题行不参与合并
NO_MERGE_PREFIX = ("#", "-", "*", ">", "|", "•", "·")

# 元信息标签行：文件编号：/ 知识分类：/ 发布日期：...
LABEL_RE = re.compile(r"^[\u4e00-\u9fff·、]{2,10}[：:]")
# 标题行：第三条 / 第一节 / 一、发现与识别 / 4.1 基本要求 / ## 标题
HEADING_RE = re.compile(
    r"^(#{1,6}\s|第[一二三四五六七八九十百]+[条章节篇部]|[一二三四五六七八九十]+、|\d+(\.\d+)*\s)")

_BLANK_LINES = re.compile(r"\n{3,}")
_CJK_SPACES = re.compile(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[\u4e00-\u9fff])")
# MinerU 输出会在中文标点后、中英文交界处插入空格，如「文件编号： DOC_NURS_001」「卧位， 床头」
# 注意：只匹配空格/制表符，不能用 \s，否则会把刚插好的换行吃掉
_PUNCT_SPACE = re.compile(r"(?<=[\u4e00-\u9fff，。、；：！？（）《》“”])[ \t]+(?=[\u4e00-\u9fffA-Za-z0-9])")
# 中文与全角括号之间的多余空格：「保障法 （节选）」->「保障法（节选）」
_SPACE_BEFORE_PAREN = re.compile(r"(?<=[\u4e00-\u9fff])[ \t]+(?=[（(])")
# 下划线被拆开：「social _worker」->「social_worker」
_UNDERSCORE_SPACE = re.compile(r"[ \t]*_[ \t]*")
# MinerU 有时把条款号和正文并进同一行，如「第三条国家保障老年人…」，需要行内拆开
_INLINE_HEADING = re.compile(
    r"(?<=[\u4e00-\u9fff0-9）。！？；…])(第[一二三四五六七八九十百]+[条章节篇部]|[一二三四五六七八九十]+、)")
# 多级编号标题（4.1 基本要求）被并进正文时拆开；需前置标点，避免误伤「低于3.9毫摩尔」这类数字
_INLINE_NUMBER = re.compile(r"([。；！？])(\d+(?:\.\d+)+\s)")
# 文档元信息标签被并进标题行时同样拆开
_INLINE_META = re.compile(
    r"(?<=[\u4e00-\u9fff）)])(文件编号：|知识分类：|文件类型：|适用角色：|权限等级：|适用地区：|发布日期：)")


def _is_structural(line: str) -> bool:
    """标题或元信息标签行，必须独立成行。"""
    return bool(LABEL_RE.match(line) or HEADING_RE.match(line))


def _should_merge(prev_line: str, next_line: str) -> bool:
    if not prev_line or not next_line:
        return False
    if prev_line[-1] in SENTENCE_ENDINGS:
        return False
    # 上一段或下一段是标题/标签：绝不合并
    if _is_structural(prev_line) or _is_structural(next_line):
        return False
    if prev_line[0] in NO_MERGE_PREFIX or next_line[0] in NO_MERGE_PREFIX:
        return False
    # 行尾是英文或数字（如版本号、编号、标准号）：多为独立语义块，不合并
    if prev_line[-1].isascii() and (prev_line[-1].isalnum() or prev_line[-1] in "-_/."):
        return False
    return True


def clean_text(text: str) -> str:
    """合并硬换行、压缩空行、清理中英文之间的多余空格，并让标题独立成行。"""
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    lines = [line.strip() for line in text.split("\n")]
    merged: list[str] = []
    for line in lines:
        if not line:
            merged.append("")
            continue
        if merged and merged[-1] and _should_merge(merged[-1], line):
            merged[-1] += line
        else:
            # 标题前补空行，保证下游能按标题层级切分
            if _is_structural(line) and merged and merged[-1]:
                merged.append("")
            merged.append(line)

    result = "\n".join(merged)
    # 行内拆分：条款号、元信息标签前面断行
    result = _INLINE_HEADING.sub(lambda m: "\n" + m.group(1), result)
    result = _INLINE_META.sub(lambda m: "\n" + m.group(1), result)
    result = _INLINE_NUMBER.sub(lambda m: m.group(1) + "\n" + m.group(2), result)
    result = _CJK_SPACES.sub("", result)
    result = _PUNCT_SPACE.sub("", result)
    result = _SPACE_BEFORE_PAREN.sub("", result)
    result = _UNDERSCORE_SPACE.sub("_", result)
    result = _BLANK_LINES.sub("\n\n", result)
    return result.strip()


def clean_pages(pages: list[ParsedPage]) -> list[ParsedPage]:
    """逐页清洗，保留页码归属，供 Chunk 记录来源页码。"""
    cleaned = []
    for page in pages:
        text = clean_text(page.text)
        if text:
            cleaned.append(ParsedPage(page_no=page.page_no, text=text))
    return cleaned
