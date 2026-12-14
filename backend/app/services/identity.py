from sqlalchemy import select

from app.persistence import tables as db
from app.services.common import Actor, DomainError


def load_identity(connection, user_id, namespace, *, growth=False):
    account = connection.execute(select(db.user.c.id, db.user.c.username, db.user.c.display_name).where(
        db.user.c.id == user_id, db.user.c.seed_namespace == namespace, db.user.c.enabled,
    )).mappings().one_or_none()
    if account is None:
        raise DomainError(401, "IDENTITY_UNAVAILABLE", "账号不存在或已停用。")

    role_names = dict(connection.execute(select(db.role.c.code, db.role.c.name).join(
        db.user_role, db.user_role.c.role_id == db.role.c.id,
    ).where(
        db.user_role.c.user_id == user_id, db.user_role.c.seed_namespace == namespace,
        db.role.c.seed_namespace == namespace,
    )).all())
    allowed = {"operator", "author", "owner"}
    if growth:
        allowed.update({"advertiser", "lead_staff"})
    if namespace is None and not role_names.keys() & allowed:
        raise DomainError(403, "WORKSPACE_FORBIDDEN", "当前角色无工作台权限。")
    ips = frozenset(connection.scalars(select(db.ip_grant.c.ip_id).where(
        db.ip_grant.c.user_id == user_id, db.ip_grant.c.seed_namespace == namespace,
    )))
    return Actor(user_id, frozenset(role_names), ips, namespace), {**account, "roles": role_names}
