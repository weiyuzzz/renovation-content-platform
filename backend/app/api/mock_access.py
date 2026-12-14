from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.core.seed_policy import DATASET
from app.persistence import tables as db
from app.services.common import Actor, DomainError


@contextmanager
def mock_transaction(request: Request, *, exclusive: bool = False) -> Iterator[Connection]:
    engine = request.app.state.engine
    if engine is None:
        raise DomainError(503, "MOCK_DATABASE_UNAVAILABLE", "测试数据库尚未连接。")
    try:
        with engine.begin() as connection:
            if exclusive and connection.dialect.name == "sqlite":
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            marker = connection.scalar(select(db.seed_dataset.c.name).where(
                db.seed_dataset.c.name == DATASET,
            ).with_for_update(read=not exclusive))
            if marker is None:
                raise DomainError(409, "SEED_REQUIRED", "请先初始化开发种子。")
            yield connection
    except IntegrityError as error:
        raise DomainError(409, "DATA_CONFLICT", "名称或账号与现有测试档案重复。") from error


def mock_identity(connection: Connection, identity: str):
    account = connection.execute(select(db.user.c.id, db.user.c.username, db.user.c.display_name).where(
        db.user.c.id == identity, db.user.c.seed_namespace == DATASET, db.user.c.enabled,
    )).mappings().one_or_none()
    if account is None:
        raise DomainError(401, "MOCK_IDENTITY_UNAVAILABLE", "测试账号不存在或已停用。")

    role_names = dict(connection.execute(select(db.role.c.code, db.role.c.name).join(
        db.user_role, db.user_role.c.role_id == db.role.c.id,
    ).where(
        db.user_role.c.user_id == identity, db.user_role.c.seed_namespace == DATASET,
        db.role.c.seed_namespace == DATASET,
    )).all())
    ips = frozenset(connection.scalars(select(db.ip_grant.c.ip_id).where(
        db.ip_grant.c.user_id == identity, db.ip_grant.c.seed_namespace == DATASET,
    )))
    return Actor(identity, frozenset(role_names), ips, DATASET), {**account, "roles": role_names}
