from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest, digest
from secrets import token_urlsafe
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.api.mock_access import mock_identity, mock_transaction
from app.core.seed_policy import DATASET
from app.persistence import tables as db
from app.api.profiles import accounts_for_role
from app.services.common import add, audit, DomainError

router = APIRouter(prefix="/mock/workspace", tags=["Mock workspace"])
COOKIE = "renovation_mock_workspace"
LIFETIME = timedelta(hours=8)
WORKSPACE_ROLES = ("operator", "owner", "author")


class SignIn(BaseModel):
    account_id: UUID


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def key_hash(request: Request, value: str) -> str:
    settings = request.app.state.settings
    material = f"{settings.environment}:{settings.db_name}:{value}".encode()
    if settings.mock_session_key:
        return digest(settings.mock_session_key.get_secret_value().encode(), material, "sha256").hex()
    return sha256(material).hexdigest()


def workspace_session(request, connection, *, write=False):
    key = request.cookies.get(COOKIE)
    if not key:
        raise DomainError(401, "DEMO_SESSION_REQUIRED", "请先登录测试工作台。")
    statement = select(db.workspace_session).where(
        db.workspace_session.c.token_hash == key_hash(request, key),
        db.workspace_session.c.seed_namespace == DATASET,
        db.workspace_session.c.expires_at > now(),
    )
    row = connection.execute(statement.with_for_update() if write else statement).mappings().one_or_none()
    if row is None:
        raise DomainError(401, "DEMO_SESSION_REQUIRED", "会话已过期，请重新登录。")
    if write and not compare_digest(row["csrf_token"].encode(), request.headers.get("X-CSRF-Token", "").encode()):
        raise DomainError(403, "CSRF_REQUIRED", "请求校验失败，请刷新后重试。")

    actor, user = mock_identity(connection, row["user_id"])
    if not actor.roles.intersection(WORKSPACE_ROLES):
        raise DomainError(403, "WORKSPACE_FORBIDDEN", "该角色目前无法使用 IP 档案。")
    return actor, user, row


@router.get("/accounts")
def demo_accounts(request: Request, all_accounts: bool = False):
    with mock_transaction(request) as connection:
        items = []
        for role in WORKSPACE_ROLES:
            matches = accounts_for_role(connection, role, DATASET)
            if all_accounts:
                items.extend({**account, "role": role} for account in matches)
            elif (account := matches.first()) is not None:
                items.append({**account, "role": role})
        if all_accounts:
            unique = {}
            for account in items:
                unique.setdefault(account["id"], account)
            items = list(unique.values())
        return {"mode": "mock", "items": items}


@router.post("/auth/login")
def login(body: SignIn, request: Request, response: Response):
    token, csrf = token_urlsafe(32), token_urlsafe(32)
    with mock_transaction(request) as connection:
        actor, user = mock_identity(connection, str(body.account_id))
        if not actor.roles.intersection(WORKSPACE_ROLES):
            raise DomainError(403, "WORKSPACE_FORBIDDEN", "该角色目前无法使用 IP 档案。")
        old_key = request.cookies.get(COOKIE)
        condition = db.workspace_session.c.expires_at <= now()
        if old_key:
            condition = condition | (db.workspace_session.c.token_hash == key_hash(request, old_key))
        connection.execute(delete(db.workspace_session).where(db.workspace_session.c.seed_namespace == DATASET, condition))
        session_id = add(connection, db.workspace_session, actor, user_id=actor.id,
                         token_hash=key_hash(request, token), csrf_token=csrf, expires_at=now() + LIFETIME)
        audit(connection, actor, "workspace.sign_in", "mock_workspace_session", session_id)
    response.set_cookie(COOKIE, token, max_age=int(LIFETIME.total_seconds()), httponly=True,
                        secure=request.url.scheme == "https", samesite="strict", path="/api/v1/mock/workspace")
    response.headers["Cache-Control"] = "no-store"
    return {"mode": "mock", "user": user, "csrf_token": csrf}


@router.get("/auth/session")
def session(request: Request, response: Response):
    with mock_transaction(request) as connection:
        _, user, row = workspace_session(request, connection)
        response.headers["Cache-Control"] = "no-store"
        return {"mode": "mock", "user": user, "csrf_token": row["csrf_token"]}


@router.post("/auth/logout", status_code=204)
def logout(request: Request):
    with mock_transaction(request) as connection:
        actor, _, row = workspace_session(request, connection, write=True)
        connection.execute(delete(db.workspace_session).where(db.workspace_session.c.id == row["id"]))
        audit(connection, actor, "workspace.sign_out", "mock_workspace_session", row["id"])
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/api/v1/mock/workspace")
    return response
