"""启动问答接口服务（FastAPI + uvicorn）。

用法：
    python scripts/serve_api.py
    python scripts/serve_api.py --port 8080 --no-warmup     # 不预热，首个请求会慢二三十秒
    uvicorn app.api.main:app --reload                       # 等价方式，开发期可加 --reload

接口文档：http://127.0.0.1:8000/docs
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import get_settings  # noqa: E402

logger = get_logger(__name__)


def main() -> None:
    setup_logging()
    settings = get_settings()
    parser = argparse.ArgumentParser(description="启动知识问答接口")
    parser.add_argument("--host", default=settings.API_HOST)
    parser.add_argument("--port", type=int, default=settings.API_PORT)
    parser.add_argument("--workers", type=int, default=1,
                        help="工作进程数；模型占内存，通常保持 1")
    parser.add_argument("--no-warmup", action="store_true", help="不预热模型")
    args = parser.parse_args()

    if args.no_warmup:
        os.environ["API_WARMUP"] = "false"
        get_settings.cache_clear()
        logger.info("已关闭模型预热")

    logger.info("接口文档：http://%s:%d/docs", args.host, args.port)
    uvicorn.run(
        "app.api.main:app",
        host=args.host,
        port=args.port,
        workers=args.workers,
        log_config=None,  # 用项目自己的日志配置，不覆盖 root handler
    )


if __name__ == "__main__":
    main()
