"""一键解析「鱼获牌」卡牌图片，结果写入 data/鱼获牌解析后/鱼牌描述.txt。

流水线：
    1) MinerU 自带 PP-OCR 识别全图文字（带坐标、置信度）
    2) 按位置规则提取：左上数字=分数、右上数字=难度、顶部大字=名称、
       属性行=尺寸+品质、能力行下方=风味描述
    3) 像素检测左上红色锚徽标 → 判定邪祟（出售需抽遗恨牌）
    4) 用图标参考表建库，对能力行图标做形状匹配 → 捕获/食用能力及效果

用法（在项目根目录 care_knowledge_agent_v1.0 下执行）：
    py -3.12 scripts/parse_fish_cards.py                     # 解析全部新图（新增/更新）
    py -3.12 scripts/parse_fish_cards.py --rebuild           # 清空 txt 后重建
    py -3.12 scripts/parse_fish_cards.py --file IMG_xxx.jpg  # 只解析一张
    py -3.12 scripts/parse_fish_cards.py --verbose           # 打印 OCR / 图标匹配明细
    py -3.12 scripts/parse_fish_cards.py --no-icons          # 跳过图标识别（只出文字）

输出行格式：
    fish-d1-00 骨鱼 分数0 难度0 小型 邪秽 出售：抽取一张遗恨牌 捕获：抽取遗恨卡牌 描述：它没有天敌，因为它不提供营养。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# MinerU 必须在 import 前拿到配置（模型路径指向项目内 D 盘目录）
os.environ.setdefault("MINERU_TOOLS_CONFIG_JSON", str(ROOT / "magic-pdf.json"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from magic_pdf.model.sub_modules.model_init import ocr_model_init  # noqa: E402

INPUT_DIR = ROOT / "data" / "鱼获牌"
OUT_FILE = ROOT / "data" / "鱼获牌解析后" / "鱼牌描述.txt"
ICON_SHEET = INPUT_DIR / "b41337e8b66e655290f7579fa5ce966c.jpg"
LABEL_CACHE = OUT_FILE.parent / "图标参考_标签.json"
INDEX_FILE = OUT_FILE.parent / "解析索引.json"

# 参考表中的「能力类」图标（其右侧图标为效果），其余图标都按效果处理
ABILITY_ICONS = {"捕获能力": "捕获", "食用能力": "食用", "翻开能力": "翻开"}
SIZE_WORDS = ("小型", "中型", "大型")
QUALITY_WORDS = ("邪秽", "邪祟", "正品")
CN_RE = re.compile(r"[一-鿿，。、？！：]+")
EXT = (".jpg", ".jpeg", ".png", ".bmp", ".webp")

HEADER = [
    "# 鱼获牌解析结果（MinerU OCR + 图标参考表形状匹配，一行一张牌）",
    "# id = fish-<组号>-<序号>；序号按图片文件名顺序从 00 起",
    "# 图标含义以 data/鱼获牌/b41337e8b66e655290f7579fa5ce966c.jpg 为准",
]


# --------------------------------------------------------------------------- #
# OCR
# --------------------------------------------------------------------------- #
def load_ocr():
    return ocr_model_init(lang="ch", det_db_box_thresh=0.2)


def ocr_image(ocr, pil_img: Image.Image) -> list[dict]:
    """返回 [{'bbox': (x0,y0,x1,y1), 'text': str, 'score': float}]。"""
    bgr = np.array(pil_img.convert("RGB"))[:, :, ::-1]
    res = ocr.ocr(bgr)
    spans = []
    for page in res or []:
        for item in page or []:
            box, (text, score) = item[0], item[1]
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            spans.append({
                "bbox": (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))),
                "text": str(text).strip(),
                "score": float(score),
            })
    return spans


# --------------------------------------------------------------------------- #
# 图标参考表
# --------------------------------------------------------------------------- #
def load_icon_labels(ocr, sheet: Path, verbose: bool = False) -> list[tuple[int, str]]:
    """OCR 参考表，取出每条说明的 y 中心（左侧同高度即对应图标）。结果做本地缓存。"""
    stamp = f"{sheet.name}|{int(sheet.stat().st_mtime)}"
    if LABEL_CACHE.exists():
        try:
            cache = json.loads(LABEL_CACHE.read_text(encoding="utf-8"))
            if cache.get("stamp") == stamp:
                return [(int(cy), lb) for cy, lb in cache["labels"]]
        except Exception:  # noqa: BLE001
            pass

    spans = ocr_image(ocr, Image.open(sheet))
    labels = [((sp["bbox"][1] + sp["bbox"][3]) // 2, sp["text"])
              for sp in spans
              if sp["bbox"][0] >= 150 and len(sp["text"]) >= 2 and sp["text"] != "图标参考"]
    labels.sort()
    if verbose:
        print(f"[图标参考表] 读到 {len(labels)} 条：")
        for cy, lb in labels:
            print(f"    y={cy:5d}  {lb}")
    LABEL_CACHE.parent.mkdir(parents=True, exist_ok=True)
    LABEL_CACHE.write_text(
        json.dumps({"stamp": stamp, "labels": labels}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return labels


def _tight(mask: np.ndarray, size: int = 96) -> np.ndarray | None:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None
    tight = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.resize(tight, (size, size), interpolation=cv2.INTER_AREA)


def build_icon_lib(sheet: Path, labels) -> list[tuple[str, np.ndarray]]:
    gray = np.array(Image.open(sheet).convert("L"))
    lib = []
    for cy, label in labels:
        crop = gray[max(cy - 58, 0):cy + 58, 28:150]      # 左侧图标列
        mask = _tight((crop < 128).astype(np.uint8))
        if mask is not None:
            lib.append((label, mask))
    return lib


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    a = (a > 0).astype(np.uint8)
    b = (b > 0).astype(np.uint8)
    return float((a & b).sum() / max((a | b).sum(), 1))


def match_icons(gray: np.ndarray, lib, band: tuple[int, int, int, int],
                min_iou: float = 0.6, verbose: bool = False) -> list[tuple[int, str, float]]:
    """识别能力行图标，返回 [(x中心, 图标名, IoU)]。band = (y0, y1, x0, x1)。"""
    y0, y1, x0, x1 = band
    crop0 = gray[y0:y1, x0:x1]
    thr, _ = cv2.threshold(crop0, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if not 0.01 < float((crop0 > thr).mean()) < 0.5:
        thr = 140                      # 卡面是深色底、浅色图标
    mask = (crop0 > thr).astype(np.uint8) * 255

    # 去掉横贯整行的装饰线（否则图标会和它粘成一整块）
    mask[(mask > 0).sum(axis=1) > mask.shape[1] * 0.55, :] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))

    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    found = []
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        if area < 250 or cw < 12 or ch < 12:
            continue
        if ch > 110 and ch > 1.5 * cw:                 # 仍与竖线粘连时取中段
            pad = (ch - 84) // 2
            if pad > 5:
                y, ch = y + pad, 84
        m = _tight((mask[y:y + ch, x:x + cw] > 0).astype(np.uint8))
        if m is None:
            continue
        ranked = sorted(((_iou(m, lm), lb) for lb, lm in lib), reverse=True)
        iou, label = ranked[0]
        second = ranked[1] if len(ranked) > 1 else (0.0, "-")
        cx = x0 + x + cw // 2
        keep = iou >= min_iou
        if verbose:
            print(f"    图标 x={cx:4d} {cw}x{ch}: {label} IoU={iou:.3f}"
                  f"（次选 {second[1]} {second[0]:.3f}）{'  *采纳' if keep else '  丢弃'}")
        if keep:
            found.append((cx, label, iou))

    found.sort()
    return found


def pair_abilities(icons, default: str = "捕获") -> list[str]:
    """把图标序列整理成 ['捕获：xxx', '食用：yyy']。

    卡面上没有能力图标（只有效果图标）时，按最常见的「捕获」记录。
    """
    out: list[str] = []
    pending = None
    for _, label, _iou in icons:
        if label in ABILITY_ICONS:
            if pending:
                out.append(f"{ABILITY_ICONS[pending]}：未识别")
            pending = label
        else:
            out.append(f"{ABILITY_ICONS.get(pending or default, default)}：{label}")
            pending = None
    if pending:
        out.append(f"{ABILITY_ICONS[pending]}：未识别")
    return out


# --------------------------------------------------------------------------- #
# 单张卡牌
# --------------------------------------------------------------------------- #
def find_ability_band(spans, w: int, h: int) -> tuple[tuple[int, int, int, int], dict | None]:
    """定位底部「能力行」：短文本、含符号或乱码、位于卡面下半部分。"""
    cands = []
    for sp in spans:
        x0, y0, x1, y1 = sp["bbox"]
        t = sp["text"]
        if not (0.5 * h < y0 < 0.95 * h):
            continue
        if len(t) > 6:                       # 长句不是能力行
            continue
        if CN_RE.fullmatch(t):               # 纯中文（描述/规则文字）不是能力行
            continue
        cands.append(sp)
    if not cands:
        return (int(h * 0.75), int(h * 0.87), int(w * 0.20), int(w * 0.80)), None
    sp = max(cands, key=lambda s: s["bbox"][1])
    x0, y0, x1, y1 = sp["bbox"]
    band = (max(y0 - 15, 0), min(y1 + 15, h), max(x0 - 45, 0), min(x1 + 45, w))
    return band, sp


def parse_card(path: Path, ocr, lib, verbose: bool = False) -> dict:
    img = Image.open(path)
    w, h = img.size
    gray = np.array(img.convert("L"))
    spans = ocr_image(ocr, img)
    if verbose:
        print(f"[OCR] {path.name}  {w}x{h}")
        for sp in spans:
            print(f"    {sp['bbox']} {sp['score']:.3f}  {sp['text']}")

    def center(sp):
        x0, y0, x1, y1 = sp["bbox"]
        return (x0 + x1) / 2 / w, (y0 + y1) / 2 / h

    band, ability_span = find_ability_band(spans, w, h)
    if verbose:
        print(f"    能力行区域 y{band[0]}-{band[1]} x{band[2]}-{band[3]}")

    # 分数 / 难度：上半部分的纯数字，最左=分数，最右=难度
    nums = [sp for sp in spans if sp["text"].isdigit() and center(sp)[1] < 0.2]
    nums.sort(key=lambda sp: sp["bbox"][0])
    score = nums[0]["text"] if nums else "?"
    level = nums[-1]["text"] if len(nums) >= 2 else "?"

    # 名称：顶部区域、非数字、非属性词、置信度最高的那个
    cands = [sp for sp in spans
             if 0.20 < center(sp)[0] < 0.85 and center(sp)[1] < 0.20
             and not sp["text"].isdigit()
             and not any(k in sp["text"] for k in SIZE_WORDS + QUALITY_WORDS)
             and len(sp["text"]) >= 2]
    name = max(cands, key=lambda sp: sp["score"])["text"] if cands else "?"

    # 属性行
    size_word, quality = "?", "?"
    for sp in spans:
        for k in SIZE_WORDS:
            if k in sp["text"]:
                size_word = k
        for k in QUALITY_WORDS:
            if k in sp["text"]:
                quality = k

    # 描述：能力行下方的长句，按 y 分行、行内按 x 排序
    top = ability_span["bbox"][3] if ability_span else int(h * 0.86)
    buckets: list[list] = []
    for sp in sorted((s for s in spans if s["bbox"][1] >= top), key=lambda s: (s["bbox"][1], s["bbox"][0])):
        t = sp["text"]
        if len(t) < 3 or t.isdigit() or not CN_RE.fullmatch(t):
            continue
        for b in buckets:
            if abs(b[0] - sp["bbox"][1]) < 40:
                b[1].append((sp["bbox"][0], t))
                break
        else:
            buckets.append([sp["bbox"][1], [(sp["bbox"][0], t)]])
    desc = "".join("".join(t for _, t in sorted(b[1])) for b in sorted(buckets, key=lambda b: b[0]))

    # 邪祟徽标：左上红色圆形锚图标
    rgb = np.array(img.convert("RGB"))[0:int(h * 0.30), 0:int(w * 0.25)].astype(int)
    red = ((rgb[:, :, 0] > 120)
           & (rgb[:, :, 0] > rgb[:, :, 1] * 1.5 + 30)
           & (rgb[:, :, 0] > rgb[:, :, 2] * 1.5 + 30))
    has_badge = int(red.sum()) > 500
    if verbose:
        print(f"    红色徽标像素={int(red.sum())} → {'邪祟' if has_badge else '无'}")

    if quality == "?":                       # OCR 没认出品质时用徽标兜底
        quality = "邪秽" if has_badge else "正品"
    sell = "抽取一张遗恨牌" if quality in ("邪秽", "邪祟") else "无"

    abilities = []
    if lib:
        icons = match_icons(gray, lib, band, verbose=verbose)
        abilities = pair_abilities(icons)
        if verbose and not any(a.startswith("捕获：") for a in abilities):
            print("    提示：未识别到「捕获能力」钩子图标，效果默认记为「捕获」")
    if not abilities:
        abilities = ["捕获：待确认"]

    return {
        "name": name, "score": score, "level": level, "size": size_word,
        "quality": quality, "sell": sell, "abilities": abilities,
        "desc": desc, "badge": has_badge,
    }


def to_line(card_id: str, c: dict) -> str:
    parts = [card_id, c["name"], f"分数{c['score']}", f"难度{c['level']}",
             c["size"], c["quality"], f"出售：{c['sell']}"]
    parts.extend(c["abilities"])
    if c["desc"]:
        parts.append(f"描述：{c['desc']}")
    return " ".join(parts)


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def read_existing():
    """返回 (头部注释行, {id: 数据行})。"""
    if not OUT_FILE.exists():
        return list(HEADER), {}
    head, rows = [], {}
    for line in OUT_FILE.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            head.append(s)
            continue
        parts = s.split()
        if parts and re.match(r"fish-\w+-\d+", parts[0]):
            rows[parts[0]] = s
    return head or list(HEADER), rows


def load_index() -> dict:
    if INDEX_FILE.exists():
        try:
            return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def main() -> int:
    ap = argparse.ArgumentParser(description="批量解析鱼获牌卡牌图片")
    ap.add_argument("--input-dir", default=str(INPUT_DIR), help="卡牌图片目录")
    ap.add_argument("--output", default=str(OUT_FILE), help="结果 txt 路径")
    ap.add_argument("--group", default="d1", help="id 组号，默认 d1")
    ap.add_argument("--file", help="只解析指定的图片（文件名或完整路径）")
    ap.add_argument("--rebuild", action="store_true", help="清空 txt 与索引后重建")
    ap.add_argument("--no-icons", action="store_true", help="跳过图标识别")
    ap.add_argument("--verbose", action="store_true", help="打印 OCR 与图标匹配明细")
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    in_dir = Path(args.input_dir)
    out_file = Path(args.output)
    if not in_dir.exists():
        print(f"目录不存在：{in_dir}")
        return 1

    if args.file:
        target = Path(args.file)
        images = [target if target.is_absolute() else in_dir / target]
    else:
        images = sorted(p for p in in_dir.iterdir()
                        if p.suffix.lower() in EXT and p.resolve() != ICON_SHEET.resolve())
    images = [p for p in images if p.exists()]
    if not images:
        print(f"{in_dir} 下没有待解析的图片")
        return 1

    ocr = load_ocr()
    lib = []
    if not args.no_icons and ICON_SHEET.exists():
        labels = load_icon_labels(ocr, ICON_SHEET, verbose=args.verbose)
        lib = build_icon_lib(ICON_SHEET, labels)
        print(f"图标库已就绪：{len(lib)} 个图标（参考表 {ICON_SHEET.name}）")
    elif not args.no_icons:
        print("未找到图标参考表，跳过图标识别（能力字段会写「待确认」）")

    index = {} if args.rebuild else load_index()
    if args.rebuild:
        head, rows = list(HEADER), {}
    else:
        head, rows = read_existing()
        # 兼容旧结果：txt 里已存在的名称复用其 id
        by_name = {ln.split()[1]: cid for cid, ln in rows.items() if len(ln.split()) > 1}

    try:
        rel = str(in_dir.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except ValueError:
        rel = str(in_dir)
    head = [h for h in head if not h.startswith("# 来源")]
    head.append("# 来源目录：" + rel)

    max_idx = max((int(m.group(2)) for m in
                   (re.match(r"fish-(\w+)-(\d+)", cid) for cid in rows)
                   if m and m.group(1) == args.group), default=-1)

    updated = added = 0
    for path in images:
        print(f"解析 {path.name} ...")
        card = parse_card(path, ocr, lib, verbose=args.verbose)
        if card["name"] == "?":
            print("  ! 未能识别名称，跳过（可加 --verbose 看 OCR 明细）")
            continue
        info = index.get(path.name)
        if info and info["id"] in rows:
            card_id = info["id"]
            updated += 1
        elif info:
            card_id = info["id"]
            added += 1
        elif not args.rebuild and card["name"] in by_name:
            card_id = by_name[card["name"]]
            updated += 1
        else:
            max_idx += 1
            card_id = f"fish-{args.group}-{max_idx:02d}"
            added += 1
        index[path.name] = {"id": card_id, "name": card["name"]}
        rows[card_id] = to_line(card_id, card)
        print(f"  -> {rows[card_id]}")

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        "\n".join(head + [""] + [rows[c] for c in sorted(rows)]) + "\n", encoding="utf-8")
    INDEX_FILE.write_text(
        json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"\n完成：新增 {added} 张，更新 {updated} 张 → {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
