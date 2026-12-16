"""A simulation has a separate opt-in grant for each writer and IP."""
from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, select, update

from app.external.model import ADAPTER, RESERVE_FEN, TOKENS_PER_FEN
from app.persistence import tables as db
from app.services.analytics import BEIJING
from app.services.common import DomainError, add, audit

policy, call = db.model_policy, db.model_call


def day():
    return datetime.now(BEIJING).date()


def eligible(conn, actor, ip_id):
    user, role, link, grant = db.user, db.role, db.user_role, db.ip_grant
    granted = select(grant.c.user_id).where(grant.c.ip_id == ip_id, grant.c.seed_namespace == actor.seed_namespace)
    writers = select(link.c.user_id).join(role, role.c.id == link.c.role_id).where(
        link.c.seed_namespace == actor.seed_namespace, role.c.seed_namespace == actor.seed_namespace,
        (role.c.code == "operator") | ((role.c.code == "author") & link.c.user_id.in_(granted)))
    query = select(user.c.id, user.c.display_name, user.c.username).where(
        user.c.seed_namespace == actor.seed_namespace, user.c.enabled, user.c.id.in_(writers))
    if "operator" not in actor.roles:
        query = query.where(user.c.id == actor.id)
    return [dict(row) for row in conn.execute(query.order_by(user.c.username)).mappings()]


def lookup(conn, actor, user_id, ip_id):
    return conn.execute(select(policy).where(
        policy.c.seed_namespace == actor.seed_namespace, policy.c.ip_id == ip_id, policy.c.user_id == user_id
    ).with_for_update()).mappings().first()


def totals(conn, policy_id, today):
    return dict(conn.execute(select(func.count().label("calls"),
        func.coalesce(func.sum(call.c.cost_fen), 0).label("spent_fen"),
        func.coalesce(func.sum(call.c.input_tokens + call.c.output_tokens), 0).label("tokens")
    ).where(call.c.policy_id == policy_id, call.c.day == today)).mappings().one())


def save(conn, actor, ip_id, user_id, body):
    current = lookup(conn, actor, user_id, ip_id)
    if body.revision != (current["revision"] if current else 0):
        raise DomainError(409, "STALE_POLICY", "配置已变化，请刷新用量后重试。")
    values = body.model_dump()
    values["revision"] += 1
    if current:
        key = current["id"]
        conn.execute(update(policy).where(policy.c.id == key).values(**values))
    else:
        key = add(conn, policy, actor, ip_id=ip_id, user_id=user_id, **values)
    audit(conn, actor, "assistant.policy", "model_policy", key, ip_id=ip_id,
          after=dict(user_id=user_id, **values))


def reserve(conn, actor, topic):
    ip_id = topic["target_ip_id"]
    grant = lookup(conn, actor, actor.id, ip_id)
    if not grant or not grant["enabled"]:
        raise DomainError(403, "MODEL_DISABLED", "当前账号尚未获准在此 IP 使用模拟模型。")
    today = day()
    usage = totals(conn, grant["id"], today)
    if usage["calls"] >= grant["daily_calls"]:
        raise DomainError(429, "CALL_LIMIT", "今日模拟次数已用完，可继续使用离线模板。")
    if usage["spent_fen"] + RESERVE_FEN > grant["budget_fen"]:
        raise DomainError(429, "MODEL_BUDGET", f"模拟预算不足，单次需预留 {RESERVE_FEN} 分。可继续使用离线模板。")
    key = add(conn, call, actor, policy_id=grant["id"], day=today, topic_id=topic["id"],
              adapter=ADAPTER, cost_fen=RESERVE_FEN, state="reserved")
    audit(conn, actor, "assistant.reserve", "model_call", key, ip_id=ip_id,
          after=dict(adapter=ADAPTER, revision=grant["revision"], reserved_fen=RESERVE_FEN))
    return dict(id=key, revision=grant["revision"])


def check(conn, actor, topic, ref, expected):
    grant = lookup(conn, actor, actor.id, topic["target_ip_id"])
    if not grant or not grant["enabled"] or grant["revision"] != ref["revision"]:
        raise DomainError(409, "MODEL_CHANGED", "模拟授权已变化，请重新核对。")
    state = conn.scalar(select(call.c.state).where(
        call.c.id == ref["id"], call.c.policy_id == grant["id"], call.c.topic_id == topic["id"],
        call.c.seed_namespace == actor.seed_namespace).with_for_update())
    if state != expected:
        raise DomainError(409, "REVIEWED", "此建议已处理或失效。")


def settle(conn, actor, topic, ref, state, usage=None, reason=None):
    cost = 0
    values = {}
    if usage:
        cost = (usage.prompt_tokens + usage.completion_tokens + TOKENS_PER_FEN - 1) // TOKENS_PER_FEN
        values = dict(input_tokens=usage.prompt_tokens, output_tokens=usage.completion_tokens)
    changed = conn.execute(update(call).where(call.c.id == ref["id"], call.c.state == "reserved").values(
        state=state, cost_fen=cost, reason=reason, **values))
    if changed.rowcount:
        add(conn, db.audit, actor, actor_id=actor.id, ip_id=topic["target_ip_id"], action="assistant.settle",
            object_type="model_call", object_id=ref["id"], request_id=str(uuid4()),
            outcome="failed" if reason else "success", after_json=dict(
                adapter=ADAPTER, cost_fen=cost, state=state, reason=reason, **values))
    return cost


def review(conn, actor, topic, ref, *, script_id=None, reason=None):
    check(conn, actor, topic, ref, "preview")
    state = "accepted" if script_id else "rejected"
    conn.execute(update(call).where(call.c.id == ref["id"]).values(state=state, script_id=script_id, reason=reason))
    audit(conn, actor, "assistant.review", "model_call", ref["id"], ip_id=topic["target_ip_id"],
          after=dict(state=state, reason=reason, script_id=script_id))


def enabled_ips(conn, actor):
    return [ip for ip in conn.scalars(select(policy.c.ip_id).where(
        policy.c.seed_namespace == actor.seed_namespace, policy.c.user_id == actor.id, policy.c.enabled
    )) if actor.can_write_ip(ip)]


def revoke_lost_access(conn, operator, user_id, target):
    """Restoring a writer role must not silently restore a previous spending grant."""
    if target["enabled"] and "operator" in target["roles"]:
        return
    allowed = target["ip_ids"] if target["enabled"] and "author" in target["roles"] else []
    rows = conn.execute(select(policy.c.id, policy.c.ip_id, policy.c.revision).where(
        policy.c.user_id == user_id, policy.c.seed_namespace == operator.seed_namespace, policy.c.enabled,
        policy.c.ip_id.not_in(allowed)).with_for_update()).all()
    for key, ip_id, revision in rows:
        conn.execute(update(policy).where(policy.c.id == key).values(enabled=False, revision=revision + 1))
        audit(conn, operator, "assistant.policy", "model_policy", key, ip_id=ip_id,
              after=dict(user_id=user_id, revision=revision + 1, enabled=False, reason="access_revoked"))
