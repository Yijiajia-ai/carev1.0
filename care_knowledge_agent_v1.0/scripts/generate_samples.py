"""生成测试数据。

产出：
    data/raw/pdf/<knowledge_type>/<类型>_<序号>_<文档名>_<版本>.pdf   35 份中文 PDF
    data/processed/<knowledge_type>/                                  清洗与分块结果目录
    data/manifest.json                                                文档元数据清单
    samples/business/*.csv                                            动态业务数据

用法：
    python scripts/generate_samples.py
"""
from __future__ import annotations

import csv
import json
import random
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pdf_writer import render_pdf  # noqa: E402
from sample_content import DOC_SPECS  # noqa: E402

DATA_DIR = ROOT / "data"
PDF_DIR = DATA_DIR / "raw" / "pdf"
PROCESSED_DIR = DATA_DIR / "processed"
SAMPLES_DIR = ROOT / "samples"
BUSINESS_DIR = SAMPLES_DIR / "business"
CATEGORIES = ["nursing", "institution", "emergency", "policy", "health"]
ORG_ID = "org_001"
SEED = 42

NAMES = [
    ("张大爷", "男"), ("李奶奶", "女"), ("王大爷", "男"), ("赵奶奶", "女"),
    ("刘大爷", "男"), ("陈奶奶", "女"), ("杨大爷", "男"), ("吴奶奶", "女"),
    ("徐大爷", "男"), ("孙奶奶", "女"), ("马大爷", "男"), ("朱奶奶", "女"),
    ("胡大爷", "男"), ("郭奶奶", "女"), ("何大爷", "男"), ("高奶奶", "女"),
    ("林大爷", "男"), ("罗奶奶", "女"), ("梁大爷", "男"), ("宋奶奶", "女"),
]
NURSING_LEVELS = ["一级护理", "二级护理", "三级护理", "特级护理"]
CONDITIONS = [
    "高血压", "2型糖尿病", "冠心病", "高血压、糖尿病", "骨质疏松",
    "脑梗后遗症", "慢性支气管炎", "认知症", "高血压、冠心病", "关节炎",
]
METRICS = {
    "systolic_bp": (110, 175, "mmHg"),
    "diastolic_bp": (60, 105, "mmHg"),
    "blood_glucose": (4.0, 12.0, "mmol/L"),
    "heart_rate": (58, 105, "次/分"),
    "body_temperature": (36.0, 38.5, "℃"),
    "spo2": (88, 100, "%"),
    "weight": (42.0, 78.0, "kg"),
}
MEDICATIONS = [
    ("苯磺酸氨氯地平片", "5mg", "每日一次"),
    ("缬沙坦胶囊", "80mg", "每日一次"),
    ("二甲双胍缓释片", "0.5g", "每日两次"),
    ("格列美脲片", "2mg", "每日一次"),
    ("阿托伐他汀钙片", "20mg", "每晚一次"),
    ("阿司匹林肠溶片", "100mg", "每日一次"),
    ("硝酸甘油片", "0.5mg", "必要时"),
    ("碳酸钙D3片", "600mg", "每日一次"),
    ("盐酸氨溴索口服液", "10ml", "每日三次"),
    ("乳果糖口服溶液", "15ml", "每日一次"),
]
MED_TIMES = {
    "每日一次": ["08:00"],
    "每日两次": ["08:00", "18:00"],
    "每日三次": ["08:00", "12:00", "18:00"],
    "每晚一次": ["20:00"],
    "必要时": [],
}
NURSING_ITEMS = [
    ("晨间护理", "协助洗漱、整理床单位", "完成，皮肤完好"),
    ("生命体征测量", "测量血压、心率、体温", "完成，数值已记录"),
    ("饮食照料", "协助早餐进食，观察吞咽情况", "进食顺利，无呛咳"),
    ("服药提醒", "按医嘱提醒并确认服药", "已服药"),
    ("翻身拍背", "协助翻身并拍背排痰", "完成，无皮肤发红"),
    ("康复训练", "协助进行关节活动度训练", "完成，耐受良好"),
    ("夜间巡视", "巡视房间，检查体位与安全", "正常，被子覆盖良好"),
    ("排泄照料", "协助如厕并清洁", "完成，记录已填写"),
    ("心理慰藉", "陪伴交流，情绪疏导", "情绪平稳"),
    ("环境整理", "整理居室，清理通道障碍", "完成，通道畅通"),
]
NURSE_IDS = ["N001", "N002", "N003"]
CAREGIVER_IDS = ["C001", "C002", "C003", "C004"]


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    print(f"  {path.relative_to(ROOT).as_posix()}  {len(rows)} 行")


INVALID_CHARS = '\\/:*?"<>|'


def _safe(text: str) -> str:
    """去掉 Windows 文件名非法字符，空格转连字符。"""
    for ch in INVALID_CHARS:
        text = text.replace(ch, "")
    return text.replace(" ", "-").strip()


def _version_token(version: str) -> str:
    """版本标签：1.0 -> v1；GB 38600-2019 -> GB-38600-2019；2018修正 -> 2018修正。"""
    try:
        return f"v{int(float(version))}"
    except ValueError:
        return _safe(version)


def build_filename(spec: dict) -> str:
    """<类型>_<序号>_<文档名>_<版本>.pdf，例如 nursing_001_养老护理员培训教材_v1.pdf。"""
    seq = int(spec["doc_id"].split("_")[-1])
    return f"{spec['knowledge_type']}_{seq:03d}_{_safe(spec['document_name'])}_{_version_token(spec['version'])}.pdf"


def build_knowledge(rng: random.Random) -> list[dict]:
    manifest = []
    for spec in DOC_SPECS:
        out_dir = PDF_DIR / spec["knowledge_type"]
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf_path = out_dir / build_filename(spec)
        render_pdf(spec, pdf_path)

        manifest.append({
            "org_id": ORG_ID,
            "doc_id": spec["doc_id"],
            "document_name": spec["document_name"],
            "file_path": pdf_path.relative_to(ROOT).as_posix(),
            "file_type": "pdf",
            "knowledge_type": spec["knowledge_type"],
            "sub_type": spec["sub_type"],
            "document_type": spec["document_type"],
            "applicable_role": spec["applicable_role"],
            "permission_level": spec["permission_level"],
            "region": spec["region"],
            "publish_date": spec["publish_date"],
            "version": spec["version"],
            "effective_status": "valid",
        })
    return manifest


def build_profiles(rng: random.Random, today: date) -> list[list]:
    rows = []
    for i in range(20):
        name, gender = NAMES[i]
        elder_id = f"E{i + 1:03d}"
        room = f"{101 + i}"
        # E001/E002 与文档示例保持一致：张大爷 101 三级护理，李奶奶 102 二级护理
        level = {0: "三级护理", 1: "二级护理"}.get(i, NURSING_LEVELS[i % len(NURSING_LEVELS)])
        rows.append([
            ORG_ID, elder_id, name, gender,
            date(1940 + rng.randint(0, 20), rng.randint(1, 12), rng.randint(1, 28)).isoformat(),
            room, "1床", level, CONDITIONS[i % len(CONDITIONS)],
            (today - timedelta(days=rng.randint(60, 900))).isoformat(),
            "active",
        ])
    _write_csv(
        BUSINESS_DIR / "elderly_profiles.csv",
        ["org_id", "elder_id", "name", "gender", "birth_date", "room_number",
         "bed_number", "nursing_level", "health_condition", "admission_date", "status"],
        rows,
    )
    return rows


def build_health_records(rng: random.Random, profiles: list[list], today: date) -> None:
    rows = []
    for _ in range(200):
        profile = rng.choice(profiles)
        elder_id = profile[1]
        metric = rng.choice(list(METRICS))
        low, high, unit = METRICS[metric]
        value = round(rng.uniform(low, high), 1)
        measured_at = datetime.combine(today - timedelta(days=rng.randint(0, 29)),
                                       datetime.min.time()) + timedelta(
            hours=rng.choice([7, 8, 9, 14, 19]), minutes=rng.randint(0, 59))
        remark = ""
        if metric == "systolic_bp" and value >= 160:
            remark = "血压偏高，已报告护士"
        if metric == "blood_glucose" and value >= 10.0:
            remark = "血糖偏高"
        if metric == "spo2" and value < 93:
            remark = "血氧偏低，密切观察"
        rows.append([ORG_ID, elder_id, metric, value, unit,
                     measured_at.isoformat(sep=" "), rng.choice(NURSE_IDS), remark])

    # 保证文档示例场景可复现：E001 张大爷今日早晨血压 165/100
    base = datetime.combine(today, datetime.min.time()) + timedelta(hours=8)
    rows.append([ORG_ID, "E001", "systolic_bp", 165.0, "mmHg",
                 base.isoformat(sep=" "), "N001", "晨测血压偏高"])
    rows.append([ORG_ID, "E001", "diastolic_bp", 100.0, "mmHg",
                 base.isoformat(sep=" "), "N001", "晨测血压偏高"])
    rows.sort(key=lambda r: r[5])
    _write_csv(
        BUSINESS_DIR / "elderly_health_records.csv",
        ["org_id", "elder_id", "metric_type", "metric_value", "unit",
         "measured_at", "measured_by", "remark"],
        rows,
    )


def build_medications(rng: random.Random, profiles: list[list], today: date) -> list[list]:
    rows = []
    med_id = 1
    for i in range(30):
        profile = profiles[i % len(profiles)]
        elder_id = profile[1]
        name, dosage, freq = MEDICATIONS[i % len(MEDICATIONS)]
        start = today - timedelta(days=rng.randint(30, 300))
        rows.append([
            med_id, ORG_ID, elder_id, name, dosage, freq,
            json.dumps(MED_TIMES[freq], ensure_ascii=False),
            start.isoformat(),
            (start + timedelta(days=rng.randint(60, 180))).isoformat(),
            "active", rng.choice(["王医师", "刘医师", "周医师"]),
        ])
        med_id += 1
    _write_csv(
        BUSINESS_DIR / "elderly_medications.csv",
        ["id", "org_id", "elder_id", "medication_name", "dosage", "frequency",
         "administration_time", "start_date", "end_date", "prescription_status", "prescribed_by"],
        rows,
    )
    return rows


def build_medication_records(rng: random.Random, medications: list[list], today: date) -> None:
    rows = []
    status_pool = ["taken"] * 7 + ["missed", "refused", "delayed", "pending", "abnormal"]
    for _ in range(100):
        med = rng.choice(medications)
        med_id, _, elder_id, _, _, freq = med[0], med[1], med[2], med[3], med[4], med[5]
        times = MED_TIMES[freq] or ["08:00"]
        hour, minute = [int(x) for x in rng.choice(times).split(":")]
        day = today - timedelta(days=rng.randint(0, 13))
        scheduled = datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=minute)
        status = rng.choice(status_pool)
        actual = ""
        if status in ("taken", "delayed", "abnormal"):
            actual = (scheduled + timedelta(minutes=rng.randint(0, 25))).isoformat(sep=" ")
        remark = {"missed": "老人未在房间，已补服", "refused": "老人拒绝服药，已告知护士",
                  "delayed": "延迟服药", "abnormal": "服药后出现恶心，已观察"}.get(status, "")
        rows.append([ORG_ID, elder_id, med_id, scheduled.isoformat(sep=" "), actual,
                     status, rng.choice(NURSE_IDS), remark])
    rows.sort(key=lambda r: r[3])
    _write_csv(
        BUSINESS_DIR / "medication_records.csv",
        ["org_id", "elder_id", "medication_id", "scheduled_time", "actual_time",
         "status", "operator_id", "remark"],
        rows,
    )


def build_nursing_records(rng: random.Random, profiles: list[list], today: date) -> None:
    rows = []
    for _ in range(200):
        profile = rng.choice(profiles)
        elder_id = profile[1]
        ntype, content, result = rng.choice(NURSING_ITEMS)
        nursing_time = datetime.combine(today - timedelta(days=rng.randint(0, 13)),
                                        datetime.min.time()) + timedelta(
            hours=rng.choice([6, 8, 9, 10, 14, 16, 20, 22]), minutes=rng.randint(0, 59))
        rows.append([ORG_ID, elder_id, ntype, content, result,
                     rng.choice(CAREGIVER_IDS), nursing_time.isoformat(sep=" ")])
    rows.sort(key=lambda r: r[6])
    _write_csv(
        BUSINESS_DIR / "nursing_records.csv",
        ["org_id", "elder_id", "nursing_type", "nursing_content",
         "nursing_result", "operator_id", "nursing_time"],
        rows,
    )


def main() -> None:
    rng = random.Random(SEED)
    today = date.today()

    BUSINESS_DIR.mkdir(parents=True, exist_ok=True)
    for category in CATEGORIES:
        proc_dir = PROCESSED_DIR / category
        proc_dir.mkdir(parents=True, exist_ok=True)
        (proc_dir / ".gitkeep").touch(exist_ok=True)

    print("静态知识文档：")
    manifest = build_knowledge(rng)
    (DATA_DIR / "manifest.json").write_text(
        json.dumps({"org_id": ORG_ID, "documents": manifest}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  data/manifest.json  {len(manifest)} 条文档元数据")

    print("动态业务数据：")
    profiles = build_profiles(rng, today)
    build_health_records(rng, profiles, today)
    medications = build_medications(rng, profiles, today)
    build_medication_records(rng, medications, today)
    build_nursing_records(rng, profiles, today)

    print("生成完成 ->", DATA_DIR.as_posix(), "与", BUSINESS_DIR.as_posix())


if __name__ == "__main__":
    main()
