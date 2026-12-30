from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "EU CBAM Compliance & Emissions Packet Generator"
    log_level: str = "INFO"
    api_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database
    database_url: str = f"sqlite+aiosqlite:///{ROOT_DIR / 'data' / 'cbam_local.db'}"
    sync_database_url: str = f"sqlite+pysqlite:///{ROOT_DIR / 'data' / 'cbam_local.db'}"

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_task_always_eager: bool = True

    # Storage (MinIO / S3 / Local immutable vault)
    storage_backend: str = "local"
    minio_endpoint: str = "http://localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin123"
    minio_bucket: str = "cbam-evidence-vault"
    minio_region: str = "ap-south-1"
    local_vault_dir: str = str(ROOT_DIR / "data" / ".vault")

    # Data directories
    data_dir: str = str(ROOT_DIR / "data")
    official_data_dir: str = str(ROOT_DIR / "data" / "official")
    seed_data_dir: str = str(ROOT_DIR / "data" / "seed")
    synthetic_data_dir: str = str(ROOT_DIR / "data" / "synthetic")
    exports_dir: str = str(ROOT_DIR / "data" / "exports")

    # Providers
    parser_provider: str = "local_deterministic"
    llm_provider: str = "deterministic_mock"
    embedding_provider: str = "deterministic_local"
    whatsapp_provider: str = "mock"
    email_provider: str = "mock"

    # Optional external API keys
    openai_api_key: str = ""
    llama_cloud_api_key: str = ""
    meta_wa_access_token: str = ""
    meta_wa_phone_number_id: str = ""
    meta_wa_verify_token: str = "cbam_india_verify_token"
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "cbam-compliance@example.in"

    # Regulatory constants
    cbam_de_minimis_tonnes: int = 50
    ist_business_start_hour: int = 9
    ist_business_start_minute: int = 30
    ist_business_end_hour: int = 19
    ist_business_end_minute: int = 30

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.api_cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
