from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select, update

from app.api.access import transaction, workspace_session
from app.persistence import tables as db
from app.services import ip_profiles
from app.services.common import add, audit, DomainError

router = APIRouter(tags=["IP profiles"])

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


def accounts_for_role(connection, role_code, namespace):
    return connection.execute(select(db.user.c.id, db.user.c.display_name, db.user.c.username).select_from(
        db.user.join(db.user_role, db.user.c.id == db.user_role.c.user_id)
        .join(db.role, db.user_role.c.role_id == db.role.c.id)
    ).where(
        db.user.c.seed_namespace == namespace, db.user.c.enabled,
        db.user_role.c.seed_namespace == namespace, db.role.c.seed_namespace == namespace,
        db.role.c.code == role_code,
    ).order_by(db.user.c.username)).mappings()


@router.get("/ips")
def list_profiles(request: Request):
    with transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection)
        result = {"mode": request.app.state.mode, "items": ip_profiles.list_profiles(connection, actor), "editors": []}
        if "operator" in actor.roles:
            result["editors"] = [dict(row) for row in accounts_for_role(connection, "author", actor.seed_namespace)]
        return result


@router.get("/ips/{profile_id}")
def profile(profile_id: UUID, request: Request):
    with transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection)
        return ip_profiles.get_profile(connection, actor, str(profile_id))


def save_profile(connection, actor, body, profile_id=None):
    actor.require_operator()
    before = None
    if profile_id is not None:
        locked = connection.scalar(select(db.ip.c.id).where(
            db.ip.c.id == profile_id, db.ip.c.seed_namespace == actor.seed_namespace,
        ).with_for_update())
        if locked is None:
            raise DomainError(404, "PROFILE_NOT_FOUND", "档案已不存在。")
        before = ip_profiles.get_profile(connection, actor, profile_id)

    values = body.model_dump(mode="json", exclude={"douyin_handle"})
    if values["owner_id"]:
        authors = {entry["id"] for entry in accounts_for_role(connection, "author", actor.seed_namespace)}
        if values["owner_id"] not in authors:
            raise DomainError(422, "INVALID_EDITOR", "请选择可用的编导账号。")
    if profile_id is None:
        profile_id = add(connection, db.ip, actor, **values)
    else:
        connection.execute(update(db.ip).where(db.ip.c.id == profile_id).values(**values))

    handle = body.douyin_handle
    # Unbinding does not change the identity of previously published videos.
    accounts = db.platform_account
    scope = (accounts.c.ip_id == profile_id, accounts.c.platform == "douyin",
             accounts.c.seed_namespace == actor.seed_namespace)
    if handle != (before and before["douyin_handle"]):
        connection.execute(update(accounts).where(*scope, accounts.c.active).values(active=False))
        if handle:
            previous = connection.scalar(select(accounts.c.id).where(*scope, accounts.c.handle == handle)
                                         .with_for_update())
            if previous:
                connection.execute(update(accounts).where(accounts.c.id == previous).values(active=True))
            else:
                add(connection, accounts, actor, ip_id=profile_id, platform="douyin", handle=handle, active=True)
    after = ip_profiles.get_profile(connection, actor, profile_id)
    audit(connection, actor, "ip.update" if before else "ip.create", "ip_account", profile_id,
          ip_id=profile_id, before=before, after=after)
    return after


@router.post("/ips", status_code=201)
def create_profile(body: ProfileInput, request: Request):
    with transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection, write=True)
        return save_profile(connection, actor, body)


@router.put("/ips/{profile_id}")
def update_profile(profile_id: UUID, body: ProfileInput, request: Request):
    with transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection, write=True)
        return save_profile(connection, actor, body, str(profile_id))
