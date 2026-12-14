from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.core.seed_policy import DATASET
from app.persistence import tables as db
from app.services.common import DomainError
from app.services.identity import load_identity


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
    return load_identity(connection, identity, DATASET)
