from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, func, select, update

from app.api.mock_access import mock_identity, mock_transaction
from app.core.seed_policy import DATASET
from app.persistence import tables as db
from app.services.common import add, audit, DomainError

router = APIRouter(prefix="/mock/workspace", tags=["Mock workspace"])
COOKIE = "renovation_mock_workspace"
LIFETIME = timedelta(hours=8)
WORKSPACE_ROLES = ("operator", "owner", "author")


class SignIn(BaseModel):
    account_id: UUID


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    canonical_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    positioning: ShortText
    voice: ShortText
    audience: ShortText
    avoid_topics: list[Topic] = Field(max_length=20)
    must_topics: list[Topic] = Field(max_length=20)
    owner_id: UUID | None
    status: Literal["active", "paused", "incubating"]
    weekly_minimum: int | None = Field(ge=0, le=365)
    douyin_handle: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)] | None


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def key_hash(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def accounts_for_role(connection, role_code):
    return connection.execute(select(db.user.c.id, db.user.c.display_name, db.user.c.username).select_from(
        db.user.join(db.user_role, db.user.c.id == db.user_role.c.user_id)
        .join(db.role, db.user_role.c.role_id == db.role.c.id)
    ).where(
        db.user.c.seed_namespace == DATASET, db.user.c.enabled,
        db.user_role.c.seed_namespace == DATASET, db.role.c.seed_namespace == DATASET,
        db.role.c.code == role_code,
    ).order_by(db.user.c.username)).mappings()


def workspace_session(request, connection, *, write=False):
    key = request.cookies.get(COOKIE)
    if not key:
        raise DomainError(401, "DEMO_SESSION_REQUIRED", "请先登录测试工作台。")
    statement = select(db.workspace_session).where(
        db.workspace_session.c.token_hash == key_hash(key),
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
            matches = accounts_for_role(connection, role)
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
            condition = condition | (db.workspace_session.c.token_hash == key_hash(old_key))
        connection.execute(delete(db.workspace_session).where(db.workspace_session.c.seed_namespace == DATASET, condition))
        session_id = add(connection, db.workspace_session, actor, user_id=actor.id,
                         token_hash=key_hash(token), csrf_token=csrf, expires_at=now() + LIFETIME)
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


def profile_query(actor):
    owner_name = select(db.user.c.display_name).where(
        db.user.c.id == db.ip.c.owner_id, db.user.c.seed_namespace == DATASET,
    ).scalar_subquery()
    handle = select(db.platform_account.c.handle).where(
        db.platform_account.c.ip_id == db.ip.c.id, db.platform_account.c.platform == "douyin",
        db.platform_account.c.seed_namespace == DATASET, db.platform_account.c.active,
    ).order_by(db.platform_account.c.id).limit(1).scalar_subquery()
    script_count = select(func.count()).select_from(db.script).where(
        db.script.c.ip_id == db.ip.c.id, db.script.c.seed_namespace == DATASET,
    ).scalar_subquery()
    video_count = select(func.count()).select_from(db.video.join(db.plan, db.video.c.plan_id == db.plan.c.id)).where(
        db.plan.c.ip_id == db.ip.c.id, db.video.c.seed_namespace == DATASET, db.plan.c.seed_namespace == DATASET,
    ).scalar_subquery()
    query = select(
        db.ip.c.id, db.ip.c.canonical_name, db.ip.c.positioning, db.ip.c.voice, db.ip.c.audience,
        db.ip.c.avoid_topics, db.ip.c.must_topics, db.ip.c.owner_id, db.ip.c.status, db.ip.c.weekly_minimum,
        owner_name.label("owner_name"), handle.label("douyin_handle"),
        script_count.label("script_count"), video_count.label("published_count"),
    ).where(db.ip.c.seed_namespace == DATASET)
    if not actor.roles.intersection({"owner", "operator"}):
        query = query.where(db.ip.c.id.in_(actor.ip_ids))
    return query


def get_profile(connection, actor, profile_id):
    row = connection.execute(profile_query(actor).where(db.ip.c.id == profile_id)).mappings().one_or_none()
    if row is None:
        raise DomainError(404, "PROFILE_NOT_FOUND", "档案不存在或超出当前账号的访问范围。")
    return dict(row)


@router.get("/ips")
def list_profiles(request: Request):
    with mock_transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection)
        items = connection.execute(profile_query(actor).order_by(db.ip.c.canonical_name, db.ip.c.id)).mappings().all()
        result = {"mode": "mock", "items": [dict(item) for item in items], "editors": []}
        if "operator" in actor.roles:
            result["editors"] = [dict(row) for row in accounts_for_role(connection, "author")]
        return result


@router.get("/ips/{profile_id}")
def profile(profile_id: UUID, request: Request):
    with mock_transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection)
        return get_profile(connection, actor, str(profile_id))


def save_profile(connection, actor, body, profile_id=None):
    actor.require_operator()
    before = None
    if profile_id is not None:
        locked = connection.scalar(select(db.ip.c.id).where(
            db.ip.c.id == profile_id, db.ip.c.seed_namespace == DATASET,
        ).with_for_update())
        if locked is None:
            raise DomainError(404, "PROFILE_NOT_FOUND", "档案已不存在。")
        before = get_profile(connection, actor, profile_id)

    values = body.model_dump(mode="json", exclude={"douyin_handle"})
    if values["owner_id"]:
        authors = {entry["id"] for entry in accounts_for_role(connection, "author")}
        if values["owner_id"] not in authors:
            raise DomainError(422, "INVALID_EDITOR", "请选择可用的编导账号。")
    if profile_id is None:
        profile_id = add(connection, db.ip, actor, **values)
    else:
        connection.execute(update(db.ip).where(db.ip.c.id == profile_id).values(**values))

    handle = body.douyin_handle
    account_id = connection.scalar(select(db.platform_account.c.id).where(
        db.platform_account.c.ip_id == profile_id, db.platform_account.c.platform == "douyin",
        db.platform_account.c.seed_namespace == DATASET,
    ).order_by(db.platform_account.c.active.desc(), db.platform_account.c.id).limit(1).with_for_update())
    if account_id is None and handle:
        add(connection, db.platform_account, actor, ip_id=profile_id, platform="douyin", handle=handle, active=True)
    if account_id is not None:
        account = {"active": False} if handle is None else {"active": True, "handle": handle}
        connection.execute(update(db.platform_account).where(db.platform_account.c.id == account_id).values(**account))
    after = get_profile(connection, actor, profile_id)
    audit(connection, actor, "ip.update" if before else "ip.create", "ip_account", profile_id,
          ip_id=profile_id, before=before, after=after)
    return after


@router.post("/ips", status_code=201)
def create_profile(body: ProfileInput, request: Request):
    with mock_transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection, write=True)
        return save_profile(connection, actor, body)


@router.put("/ips/{profile_id}")
def update_profile(profile_id: UUID, body: ProfileInput, request: Request):
    with mock_transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection, write=True)
        return save_profile(connection, actor, body, str(profile_id))
