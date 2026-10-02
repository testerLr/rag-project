from functools import lru_cache
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # 从 backend/ 启动时 .env 在上一级；从仓库根启动时在 ./.env
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "rag"
    postgres_user: str = "rag"
    postgres_password: str = "rag_dev_password"

    redis_host: str = "localhost"
    redis_port: int = 6379

    jwt_secret: str = "dev-secret-change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440

    admin_username: str = "admin"
    admin_password: str = "admin123456"

    # ---- 外部模型 API。对话与嵌入来自不同厂商，两套 base_url 和 key 必须分开配 ----

    # 对话（MiniMax）
    llm_base_url: str = "https://api.minimax.chat/v1"
    llm_api_key: str = ""
    llm_model: str = "MiniMax-M3"

    # 嵌入（阿里云百炼）
    embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    embedding_api_key: str = ""
    embedding_model: str = "qwen3.7-text-embedding"
    embedding_dim: int = 1024
    # 厂商硬上限，超了直接 400 而不是自动分批。qwen3.7-text-embedding 实测为 20。
    # 换模型必须重测这个值。
    embedding_batch_size: int = 20

    # 重排（阿里云百炼，原生接口而非 OpenAI 兼容）
    # 端点不配：它和嵌入的 /compatible-mode/v1 不是同一个根路径，拼不出来；
    # 且请求/响应结构与 OpenAI 完全不同，客户端本就得手写。换厂商是改代码不是改配置。
    rerank_model: str = "qwen3.7-text-rerank"
    # 留空则复用 embedding_api_key（当前同一账号）
    rerank_api_key: str | None = None

    # ---- 检索（两阶段：向量召回 → 重排）----
    # 召回候选数。从 8 上调到 30：重排需要更大的候选池才有意义，
    # 代价是每次提问约 2500 token 的固定重排开销
    retrieval_top_k: int = 30
    # 召回阶段相似度下限。注意这里比的是**相似度**（1 - 余弦距离），
    # 转换发生在 app/services/retrieval.py 一处，别在别处拿距离来比
    retrieval_min_score: float = 0.35
    # 重排后送进 prompt 的切片数
    rerank_top_n: int = 5
    # 重排相关度下限。实测相关文档 0.997、无关文档 0.001，区分度极干净，
    # 所以取得很保守——它只拦真正离谱的结果，不参与精细排序
    rerank_min_score: float = 0.05
    # 送进 prompt 的上下文 token 上限，超出按相似度从低到高截断
    context_max_tokens: int = 6000

    # ---- 对象存储（本地文件系统）----
    # 原 PDF 存进 storage_root 下的 {kb_id}/{document_id}/{filename}。
    # 未来要迁 S3 时加 S3ObjectStore 实现、配 env 选。
    storage_root: str = "./var/lib/rag/documents"

    # ---- 上传 ----
    # 单文件大小上限。路由层在读流时分块检查，超了直接 413。
    max_upload_mb: int = 50
    # 逗号分隔的允许后缀。用字符串而不是 list[str]，因为 pydantic-settings 解析
    # list 类型的环境变量时要求 JSON 语法，写成 ".pdf,.docx" 会直接报错。
    allowed_extensions: str = ".pdf,.docx,.doc,.md,.txt,.markdown"

    # ---- 切片 ----
    # 字符数（不是字节）。800 / 120 是 LangChain RecursiveCharacterTextSplitter
    # 的常见起始值，配合中文标点分隔符列表（见 app/services/chunking.py），
    # 一个切片大致对应一段中文段落的体量。
    chunk_size: int = 800
    chunk_overlap: int = 120

    # ---- Worker ----
    worker_concurrency: int = 2
    # 见 app/services/ingestion.py 顶部的说明：摄取失败一律落库标记，
    # 不靠 arq 重投，所以这里默认 1。
    task_max_retries: int = 1
    # worker 启动时把卡在中间态超过这个分钟数的文档重新投递
    stale_task_minutes: int = 15

    # ---- 日志 ----
    log_level: str = "INFO"
    # 置 false 后日志只记计数与耗时，不打正文
    log_include_content: bool = True

    # 仅测试使用。设了它，tests/conftest.py 就直接连这个库，不再起 testcontainers
    # 容器——用于「开发机没有 Docker，中间件部署在别的机器上」的场景。
    # 必须是专用测试库：这些测试每个用例都会 drop_all + create_all。
    test_database_url: str | None = None

    @property
    def effective_rerank_api_key(self) -> str:
        # 重排与嵌入目前是同一个阿里云账号，共用一把 key。
        # 将来若拆到不同账号，填 RERANK_API_KEY 即可，不用改代码。
        return self.rerank_api_key or self.embedding_api_key

    @property
    def allowed_extension_set(self) -> frozenset[str]:
        # 统一小写带点。上传校验前先把文件名后缀 lower() 再查这个集合。
        return frozenset(
            ext.strip().lower() for ext in self.allowed_extensions.split(",") if ext.strip()
        )

    @property
    def database_url(self) -> str:
        # 密码需做 URL 编码：含 @ : / 等字符时若不编码会拼出畸形 DSN，
        # 且只在真正连接时才暴露，排查成本高。
        password = quote(self.postgres_password, safe="")
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


# DashScope 重排的原生端点。刻意不进 Settings：
# 它拼不出来（与嵌入不同根），且请求/响应结构与 OpenAI 完全不同，
# 换成别的厂商必须改代码而不是改配置——把这件事如实写在代码里
RERANK_ENDPOINT = (
    "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
)
