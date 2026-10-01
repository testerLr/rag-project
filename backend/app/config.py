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
