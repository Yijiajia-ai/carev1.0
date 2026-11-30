"""FastAPI 应用工厂：装配路由、健康检查、预热与异常处理。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware

from app.api import qa, schemas
from app.api.deps import EMBEDDING_WEIGHT_FILES, model_ready, warmup
from app.config.logging import get_logger, setup_logging
from app.config.settings import get_settings
from app.database.postgres import session_scope
from app.llm.client import llm_enabled
from app.milvus.client import get_collection
from app.retrieval.reranker import WEIGHT_FILES

logger = get_logger(__name__)


def check_postgres() -> tuple[str, str]:
    from sqlalchemy import text

    try:
        with session_scope() as session:
            session.execute(text("select 1"))
        return "ok", ""
    except Exception as exc:  # noqa: BLE001
        return "error", str(exc)[:200]


def check_milvus() -> tuple[str, str]:
    try:
        collection = get_collection()
        return "ok", f"{collection.name} / {collection.num_entities} 条"
    except Exception as exc:  # noqa: BLE001
        return "error", str(exc)[:200]


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    settings = get_settings()
    logger.info("服务启动：%s:%s%s", settings.API_HOST, settings.API_PORT, settings.API_PREFIX)
    result = await run_in_threadpool(warmup)
    logger.info("预热结果：%s", result)
    yield
    logger.info("服务停止")


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging()
    app = FastAPI(
        title="养老知识库问答接口",
        version="1.0.0",
        description="Dense + Sparse 召回 -> RRF -> BGE-Reranker 精排 -> 回 PostgreSQL 取上下文 -> LLM 生成",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.API_CORS_ORIGINS.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(qa.router, prefix=settings.API_PREFIX)

    @app.get("/health", response_model=schemas.HealthResponse, tags=["运维"], summary="健康检查")
    @app.get(settings.API_PREFIX + "/health", response_model=schemas.HealthResponse,
             tags=["运维"], summary="健康检查")
    async def health() -> schemas.HealthResponse:
        postgres, pg_detail = await run_in_threadpool(check_postgres)
        milvus, milvus_detail = await run_in_threadpool(check_milvus)
        embed_ready, embed_detail = model_ready(settings.EMBEDDING_MODEL_DIR, EMBEDDING_WEIGHT_FILES)
        rerank_ready, rerank_detail = model_ready(settings.RERANKER_MODEL_DIR, WEIGHT_FILES)
        status = "ok" if postgres == "ok" and milvus == "ok" and embed_ready else "degraded"
        return schemas.HealthResponse(
            status=status,
            postgres=postgres,
            milvus=milvus,
            embedding_model="ok" if embed_ready else "missing",
            reranker_model="ok" if rerank_ready else "missing",
            llm="ok" if llm_enabled(settings) else "not_configured",
            details={
                "postgres": pg_detail,
                "milvus": milvus_detail,
                "embedding_model": embed_detail,
                "reranker_model": rerank_detail,
                "reranker_enabled": settings.RETRIEVAL_USE_RERANKER,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:  # pragma: no cover
        logger.exception("请求处理失败 %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": f"服务内部错误：{exc}"})

    return app


app = create_app()
