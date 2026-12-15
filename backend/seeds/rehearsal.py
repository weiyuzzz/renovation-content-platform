"""Local rehearsal of the account API. Never connects to a configured MySQL database."""
import argparse
from typing import ClassVar
from os import environ
from pathlib import Path
from cryptography.fernet import Fernet
from pydantic import SecretStr

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, select

from app.api.profiles import ProfileInput, save_profile
from app.bootstrap import bootstrap
from app.core.config import Settings
from app.core.database import make_engine
from app.main import create_app
from app.index_reminders import backfill
from app.persistence import tables as db
from app.services.word_library import publish

BACKEND = Path(__file__).resolve().parents[1]


class Rehearsal(Settings):
    connection_lab: ClassVar[bool] = True
    directory: Path

    @property
    def database_url(self):
        return URL.create("sqlite", database=str(self.directory / "accounts_test.sqlite"))


def prepare(directory, password):
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    settings = Rehearsal(_env_prefix="REHEARSAL_LOCAL_", directory=directory, environment="testing",
                         db_name="accounts_test", enable_mock_data=False, minio_endpoint="",
                         material_directory=directory / "private", check_database=True)
    if Path(settings.database_url.database).is_symlink():
        raise ValueError("演练数据库不能使用符号链接。")
    key_file = directory / "lead.key"
    if key_file.is_symlink():
        raise ValueError("密钥不能使用符号链接。")
    if not key_file.exists():
        if Path(settings.database_url.database).exists():
            raise ValueError("目录中已有数据库但缺少客资密钥。请保留原库，改用独立二期目录或恢复原密钥。")
        key_file.touch(mode=0o600, exist_ok=False)
        key_file.write_bytes(Fernet.generate_key())
    settings.lead_key = SecretStr(key_file.read_text(encoding="ascii"))
    Fernet(settings.lead_key.get_secret_value())  # Validate key before touching the database.
    settings.validate_startup()
    engine = make_engine(settings.database_url)
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "migrations"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            if connection.scalar(select(db.seed_dataset.c.name).limit(1)):
                raise ValueError("请选择独立于 Mock 的演练目录。")
            backfill(connection, settings)
            if not connection.scalar(select(db.user.c.id).limit(1)):
                actor = bootstrap(connection, "operator", password)
                for number in (1, 2):
                    save_profile(connection, actor, ProfileInput(
                        canonical_name=f"演练 IP {number}", positioning="工地记录", voice="口语化",
                        audience="装修业主", avoid_topics=["绝对承诺"], must_topics=["施工细节"],
                        owner_id=None, status="active", weekly_minimum=2, douyin_handle=f"demo-{number}",
                    ))
                publish(connection, actor, 1, [dict(term="演练禁词", risk="high", category="promise",
                                                    platform_scope="general", enabled=True)], None)
    finally:
        engine.dispose()
    return settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=BACKEND.parent / "data" / "growth-rehearsal")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        settings = prepare(args.directory, environ.pop("REHEARSAL_PASSWORD", ""))
    except ValueError as error:
        raise SystemExit(f"请检查演练目录或首次运行的 REHEARSAL_PASSWORD。{error}") from None
    uvicorn.run(create_app(settings), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
