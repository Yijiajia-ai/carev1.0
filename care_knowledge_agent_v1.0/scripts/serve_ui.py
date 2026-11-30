"""启动 Streamlit 前端页面。

用法：
    python scripts/serve_api.py     # 另开终端：接口服务
    python scripts/serve_ui.py      # 页面，默认 http://127.0.0.1:8501
    python scripts/serve_ui.py --port 8600
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
APP = ROOT / "app" / "ui" / "streamlit_app.py"

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import get_settings  # noqa: E402

logger = get_logger(__name__)


def main() -> None:
    setup_logging()
    settings = get_settings()
    parser = argparse.ArgumentParser(description="启动 Streamlit 问答页面")
    parser.add_argument("--port", type=int, default=settings.UI_PORT)
    parser.add_argument("--address", default="127.0.0.1")
    args = parser.parse_args()

    command = [
        sys.executable, "-m", "streamlit", "run", str(APP),
        "--server.address", args.address,
        "--server.port", str(args.port),
        "--browser.gatherUsageStats", "false",
        "--theme.base", "light",
    ]
    logger.info("页面地址：http://%s:%d", args.address, args.port)
    raise SystemExit(subprocess.call(command, cwd=str(ROOT)))


if __name__ == "__main__":
    main()
