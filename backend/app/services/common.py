from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
import json
from uuid import uuid4

from sqlalchemy import insert, select

from app.persistence import tables as db


class DomainError(ValueError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Actor:
    id: str
    roles: frozenset[str]
    ip_ids: frozenset[str]
    seed_namespace: str | None

    def can_read_ip(self, ip_id: str) -> bool:
        return bool(self.roles & {"owner", "operator"}) or ("author" in self.roles and ip_id in self.ip_ids)

    def can_write_ip(self, ip_id: str) -> bool:
        return "operator" in self.roles or ("author" in self.roles and ip_id in self.ip_ids)

    def require_operator(self) -> None:
        if "operator" not in self.roles:
            raise DomainError(403, "FORBIDDEN", "此操作需要操盘手权限。")


def utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def payload_hash(data: dict) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(text.encode()).hexdigest()


def add(connection, table, actor, *, record_id=None, **values):
    key = record_id or str(uuid4())
    connection.execute(insert(table).values(id=key, seed_namespace=actor.seed_namespace, **values))
    return key


def audit(connection, actor, action, object_type, object_id, *, ip_id=None, before=None, after=None, event_id=None):
    add(connection, db.audit, actor, record_id=event_id, actor_id=actor.id, ip_id=ip_id,
        action=action, object_type=object_type, object_id=object_id, outcome="success",
        before_json=before, after_json=after, request_id=str(uuid4()))


def find_ref(connection, actor, provider, namespace, kind, key):
    return connection.execute(select(db.external_ref).where(
        db.external_ref.c.seed_namespace == actor.seed_namespace,
        db.external_ref.c.provider == provider,
        db.external_ref.c.namespace == namespace,
        db.external_ref.c.object_type == kind,
        db.external_ref.c.external_id == key,
    )).mappings().one_or_none()


def store_ref(connection, actor, provider, namespace, kind, key, internal_id, digest):
    add(connection, db.external_ref, actor, provider=provider, namespace=namespace,
        object_type=kind, external_id=key, internal_id=internal_id, payload_hash=digest)
