from sqlalchemy import func, select

from app.persistence import tables as db
from app.services.common import DomainError
from app.services.scripting import visibility


def _profile_query(actor):
    owner_name = select(db.user.c.display_name).where(
        db.user.c.id == db.ip.c.owner_id, db.user.c.seed_namespace == actor.seed_namespace,
    ).scalar_subquery()
    handle = select(db.platform_account.c.handle).where(
        db.platform_account.c.ip_id == db.ip.c.id, db.platform_account.c.platform == "douyin",
        db.platform_account.c.seed_namespace == actor.seed_namespace, db.platform_account.c.active,
    ).order_by(db.platform_account.c.id).limit(1).scalar_subquery()
    script_count = select(func.count()).select_from(db.script).where(
        db.script.c.ip_id == db.ip.c.id, db.script.c.seed_namespace == actor.seed_namespace,
    ).scalar_subquery()
    video_count = select(func.count()).select_from(db.video.join(db.plan, db.video.c.plan_id == db.plan.c.id)).where(
        db.plan.c.ip_id == db.ip.c.id, db.video.c.seed_namespace == actor.seed_namespace, db.plan.c.seed_namespace == actor.seed_namespace,
    ).scalar_subquery()
    query = select(
        db.ip.c.id, db.ip.c.canonical_name, db.ip.c.positioning, db.ip.c.voice, db.ip.c.audience,
        db.ip.c.avoid_topics, db.ip.c.must_topics, db.ip.c.owner_id, db.ip.c.status, db.ip.c.weekly_minimum,
        owner_name.label("owner_name"), handle.label("douyin_handle"),
        script_count.label("script_count"), video_count.label("published_count"),
    ).where(db.ip.c.seed_namespace == actor.seed_namespace)
    return query.where(visibility(actor, db.ip.c.id))


def get_profile(connection, actor, profile_id):
    row = connection.execute(_profile_query(actor).where(db.ip.c.id == profile_id)).mappings().one_or_none()
    if row is None:
        raise DomainError(404, "PROFILE_NOT_FOUND", "档案不存在或超出当前账号的访问范围。")
    return dict(row)


def list_profiles(connection, actor):
    query = _profile_query(actor).order_by(db.ip.c.canonical_name, db.ip.c.id)
    return [dict(row) for row in connection.execute(query).mappings()]
