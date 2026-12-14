"""Create the first independent operator in an empty, migrated database."""
from os import environ
from re import fullmatch
from uuid import uuid4

from sqlalchemy import select

from app.core.config import Settings
from app.core.database import make_engine
from app.persistence import tables as db
from app.services.common import Actor, add, audit
from app.services.credentials import hash_password

ROLES = {"operator": "操盘手", "author": "编导", "owner": "老板", "advertiser": "投放", "lead_staff": "客资"}


def bootstrap(connection, username, password):
    if not fullmatch(r"[a-z][a-z0-9_.-]{2,79}", username):
        raise ValueError("请提供 3–80 位以小写字母开头的账号名。")
    if any(connection.scalar(select(table).limit(1)) for table in (db.seed_dataset, db.user, db.role, db.word_set)):
        raise ValueError("仅可初始化独立空库，已有账号、词库或种子数据。")
    actor = Actor(str(uuid4()), frozenset({"operator"}), frozenset(), None)
    connection.execute(db.user.insert().values(id=actor.id, username=username, display_name="操盘手",
                                              enabled=True, password_hash=hash_password(password)))
    for code, name in ROLES.items():
        role_id = add(connection, db.role, actor, code=code, name=name)
        if code == "operator":
            connection.execute(db.user_role.insert().values(user_id=actor.id, role_id=role_id))
    # The operator can edit the empty initial version without any demo vocabulary.
    # Submissions remain blocked until active general terms are available.
    add(connection, db.word_set, actor, version_no=1, created_by=actor.id)
    audit(connection, actor, "account.bootstrap", "user_account", actor.id)
    return actor


def main():
    settings = Settings()
    settings.validate_startup()
    if settings.enable_mock_data or settings.database_url is None:
        raise SystemExit("请关闭 Mock 并指定独立数据库。")
    engine = make_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            bootstrap(connection, environ.get("BOOTSTRAP_USERNAME", ""), environ.get("BOOTSTRAP_PASSWORD", ""))
    except ValueError as error:
        raise SystemExit(str(error)) from None
    finally:
        engine.dispose()
    print("已创建初始操盘手。请清除初始化环境变量，并在工作台配置 IP 和合规词库。")


if __name__ == "__main__":
    main()
