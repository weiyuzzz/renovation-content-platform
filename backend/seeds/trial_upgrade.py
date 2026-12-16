"""Copy a stopped personal trial into a new directory. Never migrate the source."""
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import delete, select

from app.core.database import make_engine
from app.persistence import tables as db
from app.services.leads import Vault
from seeds.rehearsal import prepare

DATABASE = "accounts_test.sqlite"
SUPPORTED = {"20261216_lead_rotation", "20261217_growth_beta", "20261218_model_usage", "20261219_studio"}


def counts(conn):
    result = {name: conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in ("user_account", "script", "material", "sales_lead", "lead_touch", "lead_follow", "ad_campaign", "campaign_spend")}

    version = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    for name in ("model_policy", "model_call"):
        result[name] = (conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                        if version in ("20261218_model_usage", "20261219_studio") else 0)
    for name in ("studio_revision", "preflight_task"):
        result[name] = conn.execute(f"SELECT count(*) FROM {name}").fetchone()[0] if version == "20261219_studio" else 0
    return result


def verify(settings):
    engine = make_engine(settings.database_url)
    try:
        with engine.begin() as conn:
            vault = Vault(settings, conn)
            for item in conn.execute(select(db.lead.c.phone_digest, db.lead.c.details)):
                if vault.digest(vault.open(item.details)["phone"]) != item.phone_digest:
                    raise ValueError("客资校验失败。")
            for ciphertext in conn.scalars(select(db.follow.c.details)):
                if not isinstance(vault.open(ciphertext), dict):
                    raise ValueError("跟进记录校验失败。")
            for item in conn.execute(select(db.material).where(db.material.c.provider == "local")):
                key = str(UUID(item.object_key))
                media = settings.media_path / key
                if (key != item.object_key or not (media / "original").is_file()
                        or (media / "original").stat().st_size != item.bytes or not (media / "thumbnail.jpg").is_file()):
                    raise ValueError("素材或缩略图缺失。")
            conn.execute(delete(db.user_session))
    finally:
        engine.dispose()


def upgrade(source, target):
    if source.is_symlink() or target.is_symlink() or target.exists():
        raise ValueError("请使用普通源目录和不存在的新目标目录。")
    source, target = source.resolve(), target.resolve()
    db_file = source / DATABASE
    key = source / "lead.key"
    media = source / "private"
    if source == target or source in target.parents or not db_file.is_file() or not key.is_file():
        raise ValueError("请指定完整且独立的旧版演练目录。")
    if any((source / (DATABASE + suffix)).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("源库存在日志文件，请先在旧版本正常停服。")
    for path in (db_file, key, media, *media.rglob("*")):
        if path.is_symlink() or path.resolve() != path or (path.exists() and not (path.is_file() or path.is_dir())):
            raise ValueError("演练目录含链接或特殊文件，请检查备份。")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / "trial"
        staged.mkdir(mode=0o700)
        with closing(sqlite3.connect(db_file.as_uri() + "?mode=ro&immutable=1", uri=True)) as old:
            version, = old.execute("SELECT version_num FROM alembic_version").fetchall()
            if version[0] not in SUPPORTED or old.execute("SELECT 1 FROM seed_dataset LIMIT 1").fetchone():
                raise ValueError("仅支持兼容的独立 V2 或 V3 个人演练包。")
            before = counts(old)
            if not before["user_account"] or old.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("源库校验未通过。")
            with closing(sqlite3.connect(staged / DATABASE)) as new:
                old.backup(new)
        (staged / "lead.key").touch(mode=0o600)
        shutil.copyfile(key, staged / "lead.key")
        if media.exists():
            shutil.copytree(media, staged / "private")
        verify(prepare(staged, ""))
        with closing(sqlite3.connect(staged / DATABASE)) as new:
            if (counts(new) != before or new.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                    or new.execute("PRAGMA foreign_key_check").fetchone()):
                raise ValueError("升级后数据核对失败。")
        if target.exists() or target.is_symlink():
            raise ValueError("目标已存在。")
        staged.rename(target)
    return before

def verify_backup(source):
    """Exercise the full restore on an ephemeral copy, including key checks."""
    with TemporaryDirectory(prefix="v2-verify-") as temp:
        return upgrade(source, Path(temp) / "check")
