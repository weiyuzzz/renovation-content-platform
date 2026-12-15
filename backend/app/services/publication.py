from datetime import UTC, datetime

from sqlalchemy import select, update

from app.external.douyin import PlaybackEntry, PublicationEntry
from app.persistence import tables as db
from app.services.observation import valid_observation
from app.services.common import DomainError, add, audit, find_ref, payload_hash, store_ref, utc_naive


def lock_record(connection, actor, table, key):
    row = connection.execute(select(table).where(
        table.c.id == key, table.c.seed_namespace == actor.seed_namespace,
    ).with_for_update()).mappings().one_or_none()
    if row is None:
        raise DomainError(404, "NOT_FOUND", "记录不存在或不属于当前数据集。")
    return row


def approved_script(connection, actor, version_id):
    version = connection.execute(select(db.version).where(
        db.version.c.id == version_id, db.version.c.seed_namespace == actor.seed_namespace,
    )).mappings().one_or_none()
    if version is None:
        raise DomainError(404, "NOT_FOUND", "找不到该脚本版本。")
    script = lock_record(connection, actor, db.script, version["script_id"])
    review = connection.scalar(select(db.review.c.to_status).where(
        db.review.c.version_id == version_id, db.review.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.review.c.created_at.desc(), db.review.c.id.desc()).limit(1))
    if review != "approved" or script["current_version_no"] != version["version_no"]:
        raise DomainError(409, "UNAPPROVED_VERSION", "当前版本没有有效定稿审核。")
    return script


def transition(connection, table, row, status):
    connection.execute(update(table).where(table.c.id == row["id"]).values(
        status=status, revision=row["revision"] + 1,
    ))


def schedule(connection, actor, version_id, scheduled_at):
    actor.require_operator()
    script = approved_script(connection, actor, version_id)
    if script["status"] != "approved":
        raise DomainError(409, "STATE_CONFLICT", "只有当前状态为已定稿的脚本才能新增排期。")
    ip = lock_record(connection, actor, db.ip, script["ip_id"])
    if ip["status"] == "paused":
        raise DomainError(409, "IP_PAUSED", "暂停的 IP 不可新增排期。")
    plan_id = add(connection, db.plan, actor, version_id=version_id, ip_id=ip["id"],
                  scheduled_at=utc_naive(scheduled_at), status="scheduled", revision=1)
    transition(connection, db.script, script, "scheduled")
    audit(connection, actor, "publication.schedule", "publish_plan", plan_id, ip_id=ip["id"],
          after={"status": "scheduled", "version_id": version_id})
    return {"id": plan_id, "status": "scheduled"}


def reschedule(connection, actor, plan_id, scheduled_at, revision):
    actor.require_operator()
    plan = lock_record(connection, actor, db.plan, plan_id)
    if plan["revision"] != revision or plan["status"] != "scheduled":
        raise DomainError(409, "STALE_PLAN", "排期已更新或已发布，请刷新列表。")
    ip = lock_record(connection, actor, db.ip, plan["ip_id"])
    if ip["status"] == "paused":
        raise DomainError(409, "IP_PAUSED", "暂停的 IP 不可改期。")
    target = utc_naive(scheduled_at)
    if target == plan["scheduled_at"]:
        return {"id": plan_id, "revision": revision}
    result = connection.execute(update(db.plan).where(
        db.plan.c.id == plan_id, db.plan.c.revision == revision,
    ).values(scheduled_at=target, revision=revision + 1))
    if result.rowcount != 1:
        raise DomainError(409, "STALE_PLAN", "排期已更新，请刷新列表。")
    audit(connection, actor, "publication.reschedule", "publish_plan", plan_id, ip_id=ip["id"],
          before={"scheduled_at": plan["scheduled_at"].isoformat() + "Z"},
          after={"scheduled_at": target.isoformat() + "Z", "version_id": plan["version_id"]})
    return {"id": plan_id, "revision": revision + 1}


def register(connection, actor, plan_id: str, entry: PublicationEntry, *, source="manual"):
    actor.require_operator()
    plan = lock_record(connection, actor, db.plan, plan_id)
    account_id = str(entry.platform_account_id)
    account = lock_record(connection, actor, db.platform_account, account_id)
    if account["ip_id"] != plan["ip_id"] or account["platform"] != "douyin" or not account["active"]:
        raise DomainError(422, "ACCOUNT_IP_CONFLICT", "请选择当前排期 IP 的有效抖音账号。")

    normalized_at = entry.published_at.astimezone(UTC)
    payload = entry.model_copy(update={"published_at": normalized_at}).model_dump(mode="json")
    if not entry.advertise:  # Keep pre-RC1 replay hashes valid.
        payload.pop("advertise")
    digest = payload_hash(payload)
    existing = connection.execute(select(db.video).where(db.video.c.plan_id == plan_id)).mappings().one_or_none()
    reference = find_ref(connection, actor, "douyin", account_id, "video", entry.external_video_id)
    if existing:
        if reference and reference["internal_id"] == existing["id"] and reference["payload_hash"] == digest:
            return {"id": existing["id"], "source": existing["source"], "replayed": True}
        raise DomainError(409, "PUBLICATION_CONFLICT", "此排期已登记成片。")
    if reference:
        raise DomainError(409, "EXTERNAL_ID_CONFLICT", "此抖音视频 ID 已绑定其他排期。")
    if plan["status"] != "scheduled":
        raise DomainError(409, "STATE_CONFLICT", "只有已排期记录才能登记发布。")

    script = approved_script(connection, actor, plan["version_id"])
    if script["ip_id"] != plan["ip_id"] or script["status"] != "scheduled":
        raise DomainError(409, "STATE_CONFLICT", "脚本当前版本或状态不允许登记。")
    video_id = add(connection, db.video, actor, plan_id=plan_id, platform_account_id=account_id,
                   registered_by=actor.id, url=str(entry.url), published_at=utc_naive(entry.published_at),
                   source=source)
    store_ref(connection, actor, "douyin", account_id, "video", entry.external_video_id, video_id, digest)
    if entry.advertise:
        key = add(connection, db.ad_request, actor, video_id=video_id, requested_by=actor.id)
        audit(connection, actor, "advertising.request", "advertising_request", key,
              ip_id=plan["ip_id"], after={"video_id": video_id})
    transition(connection, db.plan, plan, "published")
    transition(connection, db.script, script, "published")
    audit(connection, actor, "publication.register", "published_video", video_id, ip_id=plan["ip_id"],
          before={"plan_status": plan["status"]}, after={"plan_status": "published", "source": source})
    return {"id": video_id, "source": source, "replayed": False}


def record_playback(connection, actor, video_id: str, milestone: int, entry: PlaybackEntry, *, source="manual"):
    actor.require_operator()
    if milestone not in (1, 3, 7):
        raise DomainError(422, "INVALID_MILESTONE", "播放统计仅接受第 1、3、7 日。")
    video = lock_record(connection, actor, db.video, video_id)
    ip_id = connection.scalar(select(db.plan.c.ip_id).where(db.plan.c.id == video["plan_id"]))
    observed_at = utc_naive(entry.observed_at)
    if observed_at < video["published_at"]:
        raise DomainError(422, "OBSERVATION_BEFORE_PUBLICATION", "观察时间早于发布时间。")

    if not valid_observation(video["published_at"], observed_at, milestone, datetime.now(UTC).replace(tzinfo=None)):
        raise DomainError(422, "OBSERVATION_WINDOW", f"请填写北京发布日后第 {milestone} 天的实际观察时间，不能晚于当前时间。")

    existing = connection.execute(select(db.metric).where(
        db.metric.c.video_id == video_id, db.metric.c.milestone == milestone,
    )).mappings().one_or_none()
    numeric_values = entry.model_dump(exclude={"observed_at"})
    if entry.completion_rate is not None:
        numeric_values["completion_rate"] = float(entry.completion_rate)
    snapshot = {**numeric_values, "observed_at": observed_at, "recorded_by": actor.id, "source": source}
    before = None
    if existing:
        before = {key: existing[key] for key in numeric_values}
        if before["completion_rate"] is not None:
            before["completion_rate"] = float(before["completion_rate"])
        if before == numeric_values and existing["observed_at"] == observed_at and existing["source"] == source:
            return {"id": existing["id"], "milestone": milestone, "source": source, "replayed": True}
        metric_id = existing["id"]
        before["observed_at"] = existing["observed_at"].isoformat() + "Z"
        connection.execute(update(db.metric).where(db.metric.c.id == metric_id).values(**snapshot))
    else:
        metric_id = add(connection, db.metric, actor, video_id=video_id, milestone=milestone, **snapshot)
    audit(connection, actor, "playback.record", "video_metric_snapshot", metric_id, ip_id=ip_id, before=before,
          after={**numeric_values, "source": source, "observed_at": observed_at.isoformat() + "Z", "milestone": milestone})
    return {"id": metric_id, "milestone": milestone, "source": source, "replayed": False}
