import re
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_", hide_input_in_errors=True)

    environment: Literal["production", "staging", "development", "testing"] = "production"
    enable_mock_data: bool = False
    check_database: bool = True
    lead_key: SecretStr | None = None
    db_host: str | None = None
    db_port: int = Field(default=3306, ge=1, le=65535)
    db_user: str | None = None
    db_password: SecretStr | None = None
    db_name: str | None = None
    material_directory: Path | None = None
    mock_material_directory: Path | None = None
    mock_session_key: SecretStr | None = None
    ffmpeg_binary: str = "ffmpeg"
    dashboard_alert_threshold_pct: int = Field(default=30, ge=1, le=100)
    dashboard_breakout_min_samples: int = Field(default=3, ge=1)
    dashboard_breakout_multiplier: int = Field(default=3, ge=1)
    minio_endpoint: str = ""
    minio_access_key: SecretStr | None = None
    minio_secret_key: SecretStr | None = None
    minio_bucket: str | None = None

    @property
    def media_path(self) -> Path | None:
        return self.mock_media_path if self.enable_mock_data else self.material_directory

    @property
    def mock_media_path(self) -> Path | None:
        if self.mock_material_directory is None:
            return None
        if self.environment == "testing":
            directory = self.mock_material_directory.resolve() / "_testing"
            if directory.is_symlink():
                raise RuntimeError("The testing media directory must not be a symbolic link.")
            return directory
        return self.mock_material_directory

    @property
    def object_store_bucket(self) -> str:
        suffix = {"development": "dev", "testing": "test"}.get(self.environment)
        if self.minio_bucket:
            return self.minio_bucket
        if suffix:
            return f"content-materials-{suffix}"
        raise RuntimeError("Set APP_MINIO_BUCKET explicitly in staging and production.")

    def validate_startup(self, *, preview_database: URL | None = None) -> None:
        env = self.environment
        protected = env in {"production", "staging"}
        if self.material_directory and (self.enable_mock_data or protected):
            raise RuntimeError("Local account storage is only available in isolated development or testing.")
        if protected:
            if "environment" not in self.model_fields_set:
                raise RuntimeError("Set APP_ENVIRONMENT explicitly before starting staging or production.")
            if self.enable_mock_data or self.mock_material_directory is not None or self.mock_session_key:
                raise RuntimeError("Mock data, storage and session settings are forbidden in staging and production.")
            if not self.check_database or self.database_url is None:
                raise RuntimeError("Staging and production require database checks and explicit connection credentials.")
            self.require_private_secret(self.db_password, "APP_DB_PASSWORD")
            if self.db_user.strip().casefold() == "root":
                raise RuntimeError("Use a dedicated non-root database user in staging and production.")
        if self.db_name and not self.isolated_name(self.db_name, "_"):
            raise RuntimeError("APP_DB_NAME is incompatible with APP_ENVIRONMENT.")
        if preview_database is not None and not self.isolated_preview(preview_database):
            raise RuntimeError("SQLite preview requires an enabled and isolated mock database.")
        if self.enable_mock_data and (not self.check_database or (self.database_url is None and preview_database is None)):
            raise RuntimeError("Mock data requires an explicitly configured isolated database.")
        if self.mock_session_key:
            self.require_private_secret(self.mock_session_key, "APP_MOCK_SESSION_KEY")

        if self.minio_bucket and not self.isolated_name(self.minio_bucket, "-"):
            raise RuntimeError("APP_MINIO_BUCKET is incompatible with APP_ENVIRONMENT.")
        if self.minio_endpoint:
            bucket = self.object_store_bucket
            if not self.isolated_name(bucket, "-"):
                raise RuntimeError("APP_MINIO_BUCKET is incompatible with APP_ENVIRONMENT.")
            if not self.minio_access_key or not self.minio_secret_key:
                raise RuntimeError("Set both APP_MINIO_ACCESS_KEY and APP_MINIO_SECRET_KEY.")
            if protected:
                if self.minio_access_key.get_secret_value().casefold() == "minioadmin":
                    raise RuntimeError("Use a dedicated object-storage service account.")
                self.require_private_secret(self.minio_secret_key, "APP_MINIO_SECRET_KEY")
        elif protected and (self.minio_access_key or self.minio_secret_key):
            raise RuntimeError("Set APP_MINIO_ENDPOINT when supplying object-storage credentials.")

    def isolated_preview(self, url: URL) -> bool:
        if self.environment not in {"development", "testing"} or not self.enable_mock_data:
            return False
        if url.get_backend_name() != "sqlite" or url.query:
            return False
        if not self.db_name or not self.isolated_name(self.db_name, "_"):
            return False
        if url.database in {None, "", ":memory:"}:
            return self.environment == "testing"
        return self.isolated_name(Path(url.database).stem, "_")

    def isolated_name(self, name: str, separator: str) -> bool:
        suffixes = {"development": "dev", "testing": "test", "staging": "staging"}
        reserved = {"dev", "development", "test", "testing", "stage", "staging", "prod", "production"}
        tokens = re.split(r"[-_]+", name.casefold())
        if self.environment == "production":
            return not reserved.difference({"prod", "production"}).intersection(tokens)
        suffix = suffixes[self.environment]
        return name.endswith(separator + suffix) and not (reserved - {suffix}).intersection(tokens)

    @staticmethod
    def require_private_secret(secret: SecretStr | None, variable: str) -> None:
        value = secret.get_secret_value() if secret else ""
        if len(value.strip()) < 12 or value.strip().casefold() in {
            "minioadmin", "change-me-now", "replace-this-password", "replace-with-strong-password",
        }:
            raise RuntimeError(f"{variable} must contain a non-default secret of at least 12 characters.")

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
