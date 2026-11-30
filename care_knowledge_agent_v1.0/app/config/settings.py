"""全局配置：从项目根目录的 .env 读取。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BASE_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "admin"
    POSTGRES_PASSWORD: str = "admin123"
    POSTGRES_DB: str = "project_db"

    # Milvus
    MILVUS_HOST: str = "localhost"
    MILVUS_PORT: int = 19530
    MILVUS_COLLECTION: str = "elderly_knowledge"
    MILVUS_CONSISTENCY_LEVEL: str = "Strong"

    # 文档解析
    DOC_PARSER: str = "mineru"  # mineru（首选） / pypdf（无 MinerU 时的降级方案）
    MINERU_BIN: str = "magic-pdf"  # 部分版本命令名为 mineru
    MINERU_METHOD: str = "auto"  # auto / txt / ocr
    MINERU_TIMEOUT: int = 900
    # MinerU 1.x 要求配置文件；项目内自带模板，运行时注入 models-dir 后使用
    MINERU_CONFIG_FILE: str = "config/mineru.json"
    MINERU_MODELS_DIR: str = "models/mineru"

    # 检索 / 入库参数
    EMBEDDING_DIM: int = 1024
    DEFAULT_ORG_ID: str = "org_001"
    EMBED_BATCH_SIZE: int = 16

    # BGE-M3（Dense 1024 维 + Sparse 词权重）
    EMBEDDING_MODEL: str = "BAAI/bge-m3"
    EMBEDDING_MODEL_DIR: str = "models/bge-m3"
    EMBEDDING_MAX_LENGTH: int = 512
    EMBEDDING_USE_FP16: bool = False  # CPU 推理用 fp32；有 GPU 时可开
    EMBEDDING_DEVICE: str = ""        # 留空自动选择 cuda / cpu

    # BGE-Reranker（交叉编码器精排，只对少量候选打分）
    RERANKER_MODEL: str = "BAAI/bge-reranker-large"
    RERANKER_MODEL_DIR: str = "models/reranker/bge-reranker-large"
    RERANKER_MAX_LENGTH: int = 512     # 交叉编码器最长 512 token，超长会被截断
    RERANKER_BATCH_SIZE: int = 8       # CPU 上别太大，8 比较稳
    RERANKER_USE_FP16: bool = False    # CPU 推理用 fp32；有 GPU 时可开
    RERANKER_DEVICE: str = ""          # 留空自动选择 cuda / cpu

    # 混合检索（Dense + Sparse 召回 -> RRF -> Reranker 精排）
    RETRIEVAL_TOP_K: int = 5           # 最终返回条数
    RETRIEVAL_CANDIDATES: int = 20     # Dense / Sparse 各自的候选数
    RETRIEVAL_RRF_K: int = 60          # RRF 融合常数
    RETRIEVAL_INCLUDE_PARENT: bool = True  # 命中 Child 后回 PostgreSQL 取 Parent 上下文
    RETRIEVAL_USE_RERANKER: bool = True         # 是否启用精排（关闭则直接用 RRF 结果）
    RETRIEVAL_RERANK_CANDIDATES: int = 20      # 送进精排的候选条数
    RETRIEVAL_RERANK_MIN_SCORE: float = 0.0    # 精排分低于此值丢弃；0 表示不丢弃

    # LLM 生成（OpenAI 兼容协议：vLLM / Ollama / 通义 / DeepSeek 均可）
    # 不配 LLM_BASE_URL 时只检索不生成，/qa/ask 返回 mode=retrieval_only
    LLM_ENABLED: bool = True
    LLM_BASE_URL: str = ""          # 形如 http://127.0.0.1:8000/v1
    LLM_API_KEY: str = ""           # 本地 vLLM / Ollama 可留空
    LLM_MODEL: str = "qwen2.5-7b-instruct"
    LLM_TEMPERATURE: float = 0.2    # 知识问答要稳，别调高
    LLM_MAX_TOKENS: int = 1024
    LLM_TIMEOUT: int = 120

    # 问答接口
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    API_PREFIX: str = "/api/v1"
    API_CORS_ORIGINS: str = "*"     # 逗号分隔，生产环境改成具体域名
    API_WARMUP: bool = True         # 启动时加载模型，避免首个请求等二三十秒

    # 前端页面（Streamlit）
    UI_PORT: int = 8501

    # 切分参数（第一版实验值，需按检索效果调整）
    CHUNK_PARENT_TARGET: int = 1200   # Parent 目标长度
    CHUNK_PARENT_MAX: int = 1500      # Parent 上限
    CHUNK_CHILD_OVERLAP: int = 60     # Child 重叠，只在长块递归切分时生效
    CHUNK_INCLUDE_CONTEXT: bool = True  # Child 是否带"文档 > 章节"上下文行
    CHUNK_MERGE_SECTIONS: bool = False  # Child 过碎时，合并同一 Parent 内相邻小节（政策类不合并）
    CHUNK_DIR: str = "data/chunks"    # 切分结果输出目录

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
