"""LoRA 意图分类模型（Qwen3-0.6B + PEFT Adapter）。

位置：收到用户问题后、任务分发前，作为规则识别未命中时的模型兜底。
模型输出 7 类中文养老业务意图，再映射为编排层的 Intent。

transformers / torch / peft 均为可选依赖：未安装、模型缺失或推理失败时
静默降级（返回空列表），不影响原有规则识别与主链路。

模型路径可用环境变量覆盖：
  CARE_LORA_ADAPTER       adapter 目录
  CARE_LORA_BASE_MODEL    基座模型本地路径（默认自动探测 HF 缓存快照）
  CARE_HF_CACHE           需要下载时的缓存目录（默认 D:/study/tmp/hf_cache）
  CARE_INTENT_LORA_DISABLED=1  关闭模型兜底
"""

from __future__ import annotations

import glob
import os
import threading
from pathlib import Path
from typing import List, Optional

from ..schemas.common import Intent

DEFAULT_ADAPTER = str(
    Path(r"D:\study\software\PyCharm 2021.2.1\py_workspace\lora微调")
    / "script" / "qwen3_lora_5000_output" / "final_adapter"
)
BASE_MODEL_ID = "Qwen/Qwen3-0.6B"
SYSTEM_PROMPT = "判断用户问题属于哪一种养老业务意图，只输出标准意图标签。"
LABELS = (
    "健康咨询", "用药建议", "饮食规划",
    "活动推荐", "日程安排", "紧急求助", "家属同步",
)
LABEL_TO_INTENT = {
    "健康咨询": Intent.HEALTH_QUERY,
    "用药建议": Intent.KNOWLEDGE_QA,
    "饮食规划": Intent.KNOWLEDGE_QA,
    "活动推荐": Intent.ACTIVITY_QUERY,
    "日程安排": Intent.ACTIVITY_QUERY,
    "紧急求助": Intent.ALERT_EVAL,
    "家属同步": Intent.KNOWLEDGE_QA,
}

_lock = threading.RLock()
_bundle = None          # (model, tokenizer, device, torch)
_unavailable = False


def _local_base_model() -> Optional[str]:
    """优先复用已有 HF 缓存的本地快照，避免联网与下载。"""
    override = os.getenv("CARE_LORA_BASE_MODEL")
    if override:
        return override
    cache_root = Path(os.getenv("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
    pattern = str(cache_root / "hub" / "models--Qwen--Qwen3-0.6B" / "snapshots" / "*")
    dirs = [d for d in glob.glob(pattern) if Path(d, "config.json").exists()]
    return max(dirs, key=lambda p: Path(p).stat().st_mtime) if dirs else None


def _prepare_download_cache() -> None:
    """确实需要下载时，把缓存落到 D 盘，避免写入 C 盘。"""
    target = os.getenv("CARE_HF_CACHE", r"D:\study\tmp\hf_cache")
    Path(target).mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", target)
    os.environ.setdefault("TRANSFORMERS_CACHE", str(Path(target) / "hub"))


def _load_bundle() -> None:
    global _bundle, _unavailable
    if _bundle is not None or _unavailable:
        return
    with _lock:
        if _bundle is not None or _unavailable:
            return
        if os.getenv("CARE_INTENT_LORA_DISABLED") == "1":
            _unavailable = True
            return
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            from peft import PeftModel
        except ImportError:
            _unavailable = True
            return

        adapter = os.getenv("CARE_LORA_ADAPTER", DEFAULT_ADAPTER)
        if not Path(adapter, "adapter_model.safetensors").exists():
            _unavailable = True
            return
        base = _local_base_model()
        try:
            if base:
                tokenizer = AutoTokenizer.from_pretrained(
                    base, trust_remote_code=True, local_files_only=True
                )
                base_model = AutoModelForCausalLM.from_pretrained(
                    base, dtype=torch.float32, trust_remote_code=True,
                    local_files_only=True,
                )
            else:
                _prepare_download_cache()
                tokenizer = AutoTokenizer.from_pretrained(adapter, trust_remote_code=True)
                base_model = AutoModelForCausalLM.from_pretrained(
                    BASE_MODEL_ID, dtype=torch.float32, trust_remote_code=True
                )
            model = PeftModel.from_pretrained(base_model, adapter)
            device = "cuda" if torch.cuda.is_available() else "cpu"
            model.to(device).eval()
            _bundle = (model, tokenizer, device, torch)
        except Exception:
            _unavailable = True


def classify_label(text: str, max_new_tokens: int = 12) -> Optional[str]:
    """返回 7 类中文标签之一；模型不可用或无法识别时返回 None。"""
    _load_bundle()
    if _bundle is None:
        return None
    model, tokenizer, device, torch = _bundle
    try:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ]
        enc = tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True,
            enable_thinking=False, return_tensors="pt", return_dict=True,
        )
        ids = enc["input_ids"].to(device)
        mask = enc["attention_mask"].to(device)
        with torch.inference_mode():
            out = model.generate(
                input_ids=ids, attention_mask=mask,
                max_new_tokens=max_new_tokens, do_sample=False, num_beams=1,
                use_cache=True, eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.pad_token_id,
            )
        raw = tokenizer.decode(out[0][ids.shape[-1]:], skip_special_tokens=True)
        raw = "".join(raw.split())
        return next((label for label in LABELS if raw == label or raw.startswith(label)), None)
    except Exception:
        return None


def classify(text: str) -> List[Intent]:
    """把用户问题分类并映射为编排层 Intent 列表。"""
    label = classify_label(text)
    if not label:
        return []
    intent = LABEL_TO_INTENT.get(label)
    return [intent] if intent else []


def warmup() -> None:
    """后台预热模型，供服务启动时调用，避免首次问答等待加载。"""
    _load_bundle()


__all__ = ["classify", "classify_label", "warmup", "LABELS", "LABEL_TO_INTENT"]
