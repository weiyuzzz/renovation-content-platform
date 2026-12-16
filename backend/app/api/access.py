"""Resolve identity from server configuration and a session, never from request roles."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.persistence import tables as db
from app.services.common import DomainError, add, audit
from app.services.credentials import verify_password
from app.services.identity import load_identity

router = APIRouter(tags=["Account sessions"])
COOKIE = "renovation_account_session"
PATH = "/api/v1/workspace"
LIFETIME = timedelta(hours=8)


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def fingerprint(request, token):
    settings = request.app.state.settings
    return sha256(f"{settings.environment}:{settings.db_name}:{token}".encode()).hexdigest()


@contextmanager
def transaction(request, *, exclusive=False):
    if request.app.state.is_mock:
        from app.api.mock_access import mock_transaction
        with mock_transaction(request, exclusive=exclusive) as connection:
            yield connection
        return
    engine = request.app.state.engine
    if engine is None:
        raise DomainError(503, "DATABASE_UNAVAILABLE", "工作台数据库尚未连接。")
    try:
        with engine.begin() as connection:
            growth = request.url.path.startswith(PATH + "/growth/")
            topics = request.url.path.startswith(PATH + "/topics/") and request.method != "GET"
            rewrite = request.url.path.startswith(PATH + "/scripts/") and "/rewrite/" in request.url.path
            benchmark = request.url.path.startswith(PATH + "/benchmark/") and request.method != "GET"
            if (exclusive or growth or topics or rewrite or benchmark) and connection.dialect.name == "sqlite":
                # Directory, grants and totals must be read from the same snapshot.
                connection.exec_driver_sql("BEGIN IMMEDIATE" if exclusive or request.method != "GET" else "BEGIN")
            # Serialize grant changes, including the last-operator check, against active requests.
            marker = connection.scalar(select(db.role.c.id).where(
                db.role.c.code == "operator", db.role.c.seed_namespace.is_(None),
            ).with_for_update(read=not exclusive))
            if marker is None:
                raise DomainError(503, "SETUP_REQUIRED", "请先初始化独立工作台。")
            yield connection
    except IntegrityError as error:
        raise DomainError(409, "DATA_CONFLICT", "记录与已有数据冲突，请刷新后重试。") from error


def workspace_session(request, connection, *, write=False):
    if request.app.state.is_mock:
        from app.api.mock_workspace import workspace_session as mock_session
        return mock_session(request, connection, write=write)
    token = request.cookies.get(COOKIE)
    session = db.user_session
    query = select(session).where(session.c.token_hash == fingerprint(request, token),
                                  session.c.expires_at > now(), session.c.seed_namespace.is_(None))
    row = connection.execute(query.with_for_update() if write else query).mappings().first() if token else None
    if row is None:
        raise DomainError(401, "SESSION_REQUIRED", "请重新登录。")
    if write and not compare_digest(row["csrf_token"].encode(), request.headers.get("X-CSRF-Token", "").encode()):
        raise DomainError(403, "CSRF_REQUIRED", "请求校验失败，请刷新后重试。")
    actor, user = load_identity(connection, row["user_id"], None, growth=request.app.state.growth)
    if not actor.roles.intersection({"operator", "author", "owner"}) and not request.url.path.startswith(
        (PATH + "/growth/", PATH + "/auth/")
    ):
        raise DomainError(403, "LIMITED_ROLE", "该账号只能访问已授权的二期模块。")
    return actor, user, row


@contextmanager
def content_session(request):
    with transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection, write=request.method != "GET")
        yield connection, actor


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: SecretStr = Field(min_length=1, max_length=128)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response):
    with transaction(request) as connection:
        account = connection.execute(select(db.user).where(
            db.user.c.username == body.username, db.user.c.seed_namespace.is_(None),
        ).with_for_update()).mappings().first()
        timestamp = now()
        blocked = account and account["blocked_until"] and account["blocked_until"] > timestamp
        valid = verify_password(body.password.get_secret_value(), account["password_hash"] if account else None)
        if account and account["enabled"] and not blocked:
            if valid:
                actor, user = load_identity(connection, account["id"], None, growth=request.app.state.growth)
                connection.execute(update(db.user).where(db.user.c.id == actor.id).values(
                    failed_attempts=0, blocked_until=None))
                token, csrf = token_urlsafe(32), token_urlsafe(32)
                sessions = db.user_session
                expired = sessions.c.expires_at <= timestamp
                old = request.cookies.get(COOKIE)
                if old:
                    expired = expired | (sessions.c.token_hash == fingerprint(request, old))
                    if hasattr(request.app.state, "trial_sessions"):
                        request.app.state.trial_sessions.logout(fingerprint(request, old))
                connection.execute(delete(sessions).where(expired))
                key = add(connection, sessions, actor, user_id=actor.id, token_hash=fingerprint(request, token),
                          csrf_token=csrf, expires_at=timestamp + LIFETIME)
                audit(connection, actor, "workspace.sign_in", "user_session", key)
                secure = request.app.state.settings.environment in {"staging", "production"} or request.url.scheme == "https"
                response.set_cookie(COOKIE, token, max_age=int(LIFETIME.total_seconds()), httponly=True,
                                    secure=secure, samesite="strict", path=PATH)
                response.headers["Cache-Control"] = "no-store"
                return {"user": user, "csrf_token": csrf}
            attempts = account["failed_attempts"] + 1
            connection.execute(update(db.user).where(db.user.c.id == account["id"]).values(
                failed_attempts=attempts % 5, blocked_until=timestamp + timedelta(minutes=5) if attempts >= 5 else None))
    # Commit failed-attempt counters before returning a generic denial.
    raise DomainError(401, "INVALID_LOGIN", "账号或密码有误，或账号暂不可用。连续失败后请在 5 分钟后重试。")


@router.get("/auth/session")
def read_session(request: Request, response: Response):
    with transaction(request) as connection:
        _, user, row = workspace_session(request, connection)
        response.headers["Cache-Control"] = "no-store"
        return {"user": user, "csrf_token": row["csrf_token"]}


@router.post("/auth/logout", status_code=204)
def logout(request: Request):
    with transaction(request) as connection:
        actor, _, row = workspace_session(request, connection, write=True)
        connection.execute(delete(db.user_session).where(db.user_session.c.id == row["id"]))
        audit(connection, actor, "workspace.sign_out", "user_session", row["id"])
        if hasattr(request.app.state, "trial_sessions"):
            request.app.state.trial_sessions.logout(row["token_hash"])
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path=PATH)
    return response
