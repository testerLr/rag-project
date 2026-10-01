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

    embedding_model: str = "text-embedding-v4"
    embedding_dim: int = 1024

    # 仅测试使用。设了它，tests/conftest.py 就直接连这个库，不再起 testcontainers
    # 容器——用于「开发机没有 Docker，中间件部署在别的机器上」的场景。
    # 必须是专用测试库：这些测试每个用例都会 drop_all + create_all。
    test_database_url: str | None = None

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
