from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, SecretStr

from app.api.access import transaction, workspace_session
from app.services import workspace_users

router = APIRouter(prefix="/settings/users", tags=["users"])
Role = Literal["operator", "owner", "author", "advertiser", "lead_staff"]


class AccountAccess(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    password: SecretStr | None = Field(default=None, min_length=12, max_length=128)
    enabled: bool
    roles: list[Role] = Field(max_length=5)
    ip_ids: list[UUID]


class NewAccount(AccountAccess):
    username: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z][a-z0-9_.-]{2,79}$")]


class EditAccount(AccountAccess):
    expected_revision: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


@router.get("")
def list_users(request: Request, response: Response):
    with transaction(request) as connection:
        actor, _, _ = workspace_session(request, connection)
        items = workspace_users.users(connection, actor)
        roles, ips = workspace_users.options(connection, actor)
        response.headers["Cache-Control"] = "no-store"
        return {"items": items, "roles": roles, "ips": ips}


@router.post("", status_code=201)
def create_user(body: NewAccount, request: Request):
    with transaction(request, exclusive=True) as connection:
        actor, _, _ = workspace_session(request, connection, write=True)
        return workspace_users.save_user(connection, actor, body)


@router.put("/{user_id}")
def update_user(user_id: UUID, body: EditAccount, request: Request):
    with transaction(request, exclusive=True) as connection:
        actor, _, _ = workspace_session(request, connection, write=True)
        return workspace_users.save_user(connection, actor, body, str(user_id))
