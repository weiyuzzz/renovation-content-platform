from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_")

    environment: Literal["production", "development", "testing"] = "production"
    enable_mock_data: bool = False
    check_database: bool = True
    db_host: str | None = None
    db_port: int = Field(default=3306, ge=1, le=65535)
    db_user: str | None = None
    db_password: SecretStr | None = None
    db_name: str | None = None
    mock_material_directory: Path | None = None
    ffmpeg_binary: str = "ffmpeg"
    dashboard_alert_threshold_pct: int = Field(default=30, ge=1, le=100)
    dashboard_breakout_min_samples: int = Field(default=3, ge=1)
    dashboard_breakout_multiplier: int = Field(default=3, ge=1)
    minio_endpoint: str = ""
    minio_access_key: SecretStr | None = None
    minio_secret_key: SecretStr | None = None
    minio_bucket: str = "content-materials-dev"

    @property
    def database_url(self) -> URL | None:
        password = self.db_password.get_secret_value() if self.db_password else None
        if not all((self.db_host, self.db_user, password, self.db_name)):
            return None

        return URL.create(
            "mysql+pymysql",
            username=self.db_user,
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
            query={"charset": "utf8mb4"},
        )
