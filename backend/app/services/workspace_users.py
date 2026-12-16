from collections import defaultdict

from sqlalchemy import delete, insert, select, update

from app.persistence import tables as db
from app.services.credentials import hash_password
from app.services.common import DomainError, add, audit, payload_hash

ACCESS_FIELDS = ("enabled", "roles", "ip_ids")
USER_ACTIONS = ("workspace.user_create", "workspace.user_update")


def scoped(actor, table):
    return table.c.seed_namespace == actor.seed_namespace


def options(connection, actor):
    roles = connection.execute(select(db.role.c.id, db.role.c.code, db.role.c.name)
                               .where(scoped(actor, db.role)).order_by(db.role.c.name)).mappings()
    ips = connection.execute(select(db.ip.c.id, db.ip.c.canonical_name)
                             .where(scoped(actor, db.ip)).order_by(db.ip.c.canonical_name)).mappings()
    return [dict(row) for row in roles], [dict(row) for row in ips]


def users(connection, actor, user_id=None):
    actor.require_operator()
    user, link, grant, role, ip = db.user, db.user_role, db.ip_grant, db.role, db.ip
    statement = select(user.c.id, user.c.username, user.c.display_name, user.c.enabled).where(scoped(actor, user))
    if user_id is not None:
        statement = statement.where(user.c.id == user_id)
    accounts = connection.execute(statement.order_by(user.c.username, user.c.id)).mappings().all()
    if not accounts:
        return []

    ids = [row["id"] for row in accounts]
    roles, grants = defaultdict(list), defaultdict(list)
    for owner_id, code in connection.execute(select(link.c.user_id, role.c.code).join(role).where(
        scoped(actor, link), scoped(actor, role), link.c.user_id.in_(ids),
    )):
        roles[owner_id].append(code)
    for owner_id, ip_id in connection.execute(select(grant.c.user_id, ip.c.id).join(ip).where(
        scoped(actor, grant), scoped(actor, ip), grant.c.user_id.in_(ids),
    )):
        grants[owner_id].append(ip_id)
    rows = [{**row, "roles": sorted(roles[row["id"]]), "ip_ids": sorted(grants[row["id"]])} for row in accounts]
    return [{**row, "revision": payload_hash(row)} for row in rows]


def access_snapshot(row):
    return {key: row[key] for key in ACCESS_FIELDS}


def replace_links(connection, actor, table, user_id, target_key, ids):
    connection.execute(delete(table).where(table.c.user_id == user_id, scoped(actor, table)))
    if ids:
        connection.execute(insert(table), [
            {"user_id": user_id, target_key: key, "seed_namespace": actor.seed_namespace} for key in ids
        ])


def save_user(connection, actor, body, user_id=None):
    actor.require_operator()
    if actor.seed_namespace is None and user_id is None and not body.password:
        raise DomainError(422, "PASSWORD_REQUIRED", "请填写初始密码。")
    password = hash_password(body.password.get_secret_value()) if body.password and actor.seed_namespace is None else None
    roles, ips = options(connection, actor)
    role_ids = {row["code"]: row["id"] for row in roles}
    ip_ids = {row["id"] for row in ips}
    requested_roles, requested_ips = sorted(set(body.roles)), sorted({str(ip_id) for ip_id in body.ip_ids})
    if set(requested_roles) - role_ids.keys() or set(requested_ips) - ip_ids:
        raise DomainError(422, "INVALID_ACCESS_SCOPE", "请选择当前环境中的角色和 IP。")

    target = {"display_name": body.display_name, "enabled": body.enabled,
              "roles": requested_roles, "ip_ids": requested_ips}
    before = None
    if user_id is None:
        user_id = add(connection, db.user, actor, username=body.username, display_name=body.display_name,
                      enabled=body.enabled, password_hash=password)
    else:
        current = users(connection, actor, user_id)
        if not current:
            raise DomainError(404, "USER_NOT_FOUND", "找不到该账号。")
        before = current[0]
        if not password and all(before[field] == value for field, value in target.items()):
            return {**before, "session_revoked": False}
        if before["revision"] != body.expected_revision:
            raise DomainError(409, "STALE_USER", "账号已被其他操作更新，请重新载入后保存。")
        if before["enabled"] and "operator" in before["roles"] and (
            not body.enabled or "operator" not in requested_roles
        ):
            other_operator = connection.scalar(select(db.user.c.id).join(db.user_role).where(
                scoped(actor, db.user), scoped(actor, db.user_role), db.user.c.enabled,
                db.user.c.id != user_id, db.user_role.c.role_id == role_ids["operator"],
            ).limit(1))
            if other_operator is None:
                raise DomainError(409, "LAST_OPERATOR", "请保留至少一个启用的操盘手账号。")
        connection.execute(update(db.user).where(db.user.c.id == user_id, scoped(actor, db.user))
                           .values(display_name=body.display_name, enabled=body.enabled))
        if password:
            connection.execute(update(db.user).where(db.user.c.id == user_id)
                               .values(password_hash=password, failed_attempts=0, blocked_until=None))
            audit(connection, actor, "account.password_reset", "user_account", user_id)

    access_changed = before is not None and access_snapshot(before) != access_snapshot(target)
    if before is None or access_changed:
        replace_links(connection, actor, db.user_role, user_id, "role_id", [role_ids[code] for code in requested_roles])
        replace_links(connection, actor, db.ip_grant, user_id, "ip_id", requested_ips)
    if access_changed and actor.seed_namespace is None:
        from app.services.model_usage import revoke_lost_access
        revoke_lost_access(connection, actor, user_id, target)
    revoke = access_changed or (before is not None and password is not None)
    if revoke:
        sessions = db.workspace_session if actor.seed_namespace else db.user_session
        connection.execute(delete(sessions).where(sessions.c.user_id == user_id, scoped(actor, sessions)))

    action = "workspace.user_create" if before is None else "workspace.user_update"
    audit(connection, actor, action, "user_account", user_id,
          before=access_snapshot(before) if before else None, after=access_snapshot(target))
    return {**users(connection, actor, user_id)[0], "session_revoked": revoke}
