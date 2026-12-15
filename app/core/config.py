from pathlib import Path
from typing import Annotated

from pydantic import Field, HttpUrl, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_ignore_empty=True,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Аптечный склад"
    debug: bool = False

    database_url: PostgresDsn
    session_secret: Annotated[SecretStr, Field(min_length=32)]
    mdlp_simulator_url: HttpUrl = HttpUrl("http://127.0.0.1:8001")
    evotor_api_key: Annotated[SecretStr, Field(min_length=32)] | None = None
    mdlp_api_key: Annotated[SecretStr, Field(min_length=32)] | None = None
    session_ttl_seconds: Annotated[int, Field(gt=0)] = 8 * 60 * 60
    invoice_max_bytes: Annotated[int, Field(gt=0)] = 2 * 1024 * 1024
    warehouse_inn: (
        Annotated[str, Field(pattern=r"^(?:[0-9]{10}|[0-9]{12})$")] | None
    ) = None
    app_origin: HttpUrl = HttpUrl("http://localhost:8000")


settings = Settings()
