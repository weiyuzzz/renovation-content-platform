"""Offline rotation for a stopped, isolated V2 account database. No HTTP entry point."""
from base64 import urlsafe_b64decode
import json
import os

from cryptography.fernet import Fernet
from sqlalchemy import bindparam, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.database import make_engine
from app.persistence import tables as db
from app.services.leads import Vault


def rewrite(conn, table, old, new):
    last, count = "", 0
    columns = [table.c.id, table.c.details]
    if table is db.lead:
        columns.append(table.c.phone_digest)
    update = table.update().where(table.c.id == bindparam("row_id")).values(details=bindparam("sealed"))
    while True:
        rows = conn.execute(select(*columns).where(table.c.id > last).order_by(table.c.id)
                            .limit(250).with_for_update()).all()
        if not rows:
            return count
        batch = []
        for row in rows:
            data = old.open(row.details)
            if table is db.lead and old.digest(data["phone"]) != row.phone_digest:
                raise ValueError("客资索引与档案不符。")
            sealed = new.encrypt(json.dumps(data, ensure_ascii=False).encode())
            if json.loads(new.decrypt(sealed)) != data:
                raise ValueError("密文校验失败。")
            batch.append(dict(row_id=row.id, sealed=sealed.decode()))
        conn.execute(update, batch)
        last = rows[-1].id
        count += len(rows)


def rotate(settings, next_key):
    settings.validate_startup()
    if settings.environment not in {"development", "testing"} or settings.enable_mock_data:
        raise ValueError("只允许独立开发或测试库。")
    if not settings.database_url or not settings.lead_key or not next_key:
        raise ValueError("缺少独立数据库或密钥配置。")
    new = Fernet(next_key)
    if urlsafe_b64decode(next_key) == urlsafe_b64decode(settings.lead_key.get_secret_value()):
        raise ValueError("新旧密钥不能相同。")
    engine = make_engine(settings.database_url)
    try:
        with engine.begin() as conn:
            if conn.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            # All workspace transactions share this marker. Exclude writes and grant changes.
            marker = conn.scalar(select(db.role.c.id).where(
                db.role.c.code == "operator", db.role.c.seed_namespace.is_(None)).with_for_update())
            if not marker or conn.scalar(select(db.seed_dataset.c.name).limit(1)):
                raise ValueError("请选择已初始化的独立账号库。")
            old = Vault(settings, conn)
            profiles = rewrite(conn, db.lead, old, new)
            followups = rewrite(conn, db.follow, old, new)
            log = db.lead_rotation
            if old.generation:
                conn.execute(log.update().where(log.c.generation == old.generation).values(wrapped_index=None))
            generation = old.generation + 1
            conn.execute(log.insert().values(generation=generation, profiles=profiles, followups=followups,
                                             wrapped_index=new.encrypt(old.lookup).decode()))
            conn.execute(db.user_session.delete())
        return dict(generation=generation, profiles=profiles, followups=followups)
    finally:
        engine.dispose()


def main():
    try:
        result = rotate(Settings(), os.environ.pop("LEAD_NEXT_KEY", ""))
    except (ValueError, KeyError, RuntimeError, SQLAlchemyError):
        raise SystemExit("轮换未确认完成。保持停服，核对隔离库、版本、轮换记录、备份和配套密钥。") from None
    print("轮换完成。请切换配套密钥并重新登录。", result)


if __name__ == "__main__":
    main()
