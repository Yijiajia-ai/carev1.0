import threading

import uvicorn

from care_agent import create_app

app = create_app()


def _warmup_intent_model() -> None:
    """后台预热 LoRA 意图模型，避免首次问答等待模型加载。"""
    try:
        from care_agent.orchestration.lora_intent import warmup
        warmup()
    except Exception:
        pass


if __name__ == "__main__":
    threading.Thread(target=_warmup_intent_model, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8000)
