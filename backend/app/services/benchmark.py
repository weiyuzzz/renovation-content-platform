from sqlalchemy import select, update

from app.contracts.script import PlatformCopy, PlatformTitles, ScriptContent, ScriptDraft
from app.persistence import tables as db
from app.services import scripting
from app.services.common import DomainError, add, audit
from app.services.publication import lock_record


def video_query(actor):
    accounts = db.benchmark_account
    videos = db.benchmark_video
    return select(videos, accounts.c.name.label("account_name"), accounts.c.platform).join(
        accounts, accounts.c.id == videos.c.account_id,
    ).where(videos.c.seed_namespace == actor.seed_namespace, accounts.c.seed_namespace == actor.seed_namespace)


def video_payload(row):
    return {
        **row, "collected_at": row["collected_at"].isoformat() + "Z",
        **{metric: str(row[metric]) if row[metric] is not None else None for metric in ("views", "likes", "comments")},
    }


def video_detail(connection, actor, video_id):
    row = connection.execute(video_query(actor).where(db.benchmark_video.c.id == video_id)).mappings().one_or_none()
    if row is None:
        raise DomainError(404, "NOT_FOUND", "找不到该对标视频。")
    return video_payload(row)


def catalog(connection, actor, q, source, account_id, offset, limit):
    accounts = db.benchmark_account
    videos = db.benchmark_video
    scope = actor.seed_namespace
    account_query = select(accounts).where(accounts.c.seed_namespace == scope)
    if source:
        account_query = account_query.where(accounts.c.source == source)
    account_rows = connection.execute(account_query.order_by(accounts.c.name, accounts.c.id)).mappings()
    query = video_query(actor)
    if source:
        query = query.where(videos.c.source == source)
    if account_id:
        query = query.where(videos.c.account_id == account_id)
    if q:
        query = query.where(accounts.c.name.contains(q, autoescape=True) | videos.c.url.contains(q, autoescape=True))
    rows = connection.execute(query.order_by(
        videos.c.collected_at.desc(), videos.c.id,
    ).limit(limit + 1).offset(offset)).mappings().all()
    return {
        "accounts": [{**row, "follower_count": str(row["follower_count"]) if row["follower_count"] is not None else None}
                     for row in account_rows],
        "has_more": len(rows) > limit,
        "videos": [video_payload(row) for row in rows[:limit]],
    }


def analyses(connection, actor, video_id):
    found_video = connection.scalar(select(db.benchmark_video.c.id).where(
        db.benchmark_video.c.id == video_id, db.benchmark_video.c.seed_namespace == actor.seed_namespace,
    ))
    if found_video is None:
        raise DomainError(404, "NOT_FOUND", "找不到该对标视频。")
    return [dict(row) for row in connection.execute(select(db.analysis).where(
        db.analysis.c.seed_namespace == actor.seed_namespace, db.analysis.c.video_id == video_id,
        scripting.visibility(actor, db.analysis.c.target_ip_id),
    ).order_by(db.analysis.c.created_at.desc(), db.analysis.c.id)).mappings()]


def create_analysis(connection, actor, video_id, body):
    ip_id = str(body.target_ip_id)
    scripting.require_access(actor, ip_id, write=True)
    lock_record(connection, actor, db.ip, ip_id)
    lock_record(connection, actor, db.benchmark_video, video_id)
    key = add(connection, db.analysis, actor, video_id=video_id, author_id=actor.id,
              **body.model_dump(mode="json"))
    audit(connection, actor, "benchmark.analyze", "benchmark_analysis", key, ip_id=ip_id)
    return {"id": key}


def list_topics(connection, actor, status, ip_id):
    topic = db.topic
    analysis = db.analysis
    ip = db.ip
    query = select(topic, analysis.c.video_id, ip.c.canonical_name.label("ip_name")).join(
        analysis, analysis.c.id == topic.c.analysis_id,
    ).join(ip, ip.c.id == topic.c.target_ip_id).where(
        topic.c.seed_namespace == actor.seed_namespace, analysis.c.seed_namespace == actor.seed_namespace,
        analysis.c.target_ip_id == topic.c.target_ip_id, ip.c.seed_namespace == actor.seed_namespace,
        scripting.visibility(actor, topic.c.target_ip_id),
    )
    if status:
        query = query.where(topic.c.status == status)
    if ip_id:
        query = query.where(topic.c.target_ip_id == ip_id)
    rows = [dict(row) for row in connection.execute(query.order_by(topic.c.created_at.desc(), topic.c.title, topic.c.id)).mappings()]
    script = db.script
    scripts = {}
    if rows:
        for row in connection.execute(select(script.c.id, script.c.topic_id, script.c.ip_id, script.c.title).where(
            script.c.seed_namespace == actor.seed_namespace,
            script.c.topic_id.in_([topic["id"] for topic in rows]),
            scripting.visibility(actor, script.c.ip_id),
        ).order_by(script.c.title, script.c.id)).mappings():
            scripts.setdefault((row["topic_id"], row["ip_id"]), []).append({"id": row["id"], "title": row["title"]})
    return [{**row, "scripts": scripts.get((row["id"], row["target_ip_id"]), [])} for row in rows]


def create_topic(connection, actor, analysis_id, body):
    analysis = lock_record(connection, actor, db.analysis, analysis_id)
    ip_id = analysis["target_ip_id"]
    scripting.require_access(actor, ip_id, write=True)
    key = add(connection, db.topic, actor, analysis_id=analysis_id, target_ip_id=ip_id,
              status="pending", **body.model_dump())
    audit(connection, actor, "topic.create", "topic", key, ip_id=ip_id, after={"status": "pending"})
    return {"id": key}


def change_topic_status(connection, actor, topic_id, status):
    topic = lock_record(connection, actor, db.topic, topic_id)
    ip_id = topic["target_ip_id"]
    scripting.require_access(actor, ip_id, write=True)
    if topic["status"] != status:
        connection.execute(update(db.topic).where(db.topic.c.id == topic_id).values(status=status))
        audit(connection, actor, "topic.status", "topic", topic_id, ip_id=ip_id,
              before={"status": topic["status"]}, after={"status": status})
    return {"status": status}


def topic_draft(connection, actor, topic_id, *, suggestion: ScriptContent | None = None):
    topic = lock_record(connection, actor, db.topic, topic_id)
    ip_id = topic["target_ip_id"]
    scripting.require_access(actor, ip_id, write=True)
    if topic["status"] == "discarded":
        raise DomainError(409, "TOPIC_DISCARDED", "请先恢复已废弃选题。")
    existing = connection.scalar(select(db.script.c.id).where(
        db.script.c.topic_id == topic_id, db.script.c.ip_id == ip_id,
        db.script.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.script.c.created_at, db.script.c.id).limit(1).with_for_update())
    if existing:
        return {"id": existing}
    content = suggestion or ScriptContent(
        content_provider=None, construction_phase=None, main_content=topic["description"],
        opening=None, middle=None, ending=None, compliance_checklist=[],
        platform_copy=PlatformCopy(douyin=None, xiaohongshu=None, wechat_moments=None),
        cover_title_reference=None, alternative_titles=PlatformTitles(douyin=[], xiaohongshu=[], wechat_moments=[]),
        video_tag_references=[],
    )
    script_id = scripting.save_draft(connection, actor, ScriptDraft(ip_id=ip_id, title=topic["title"], content=content))
    connection.execute(update(db.script).where(db.script.c.id == script_id).values(topic_id=topic_id))
    audit(connection, actor, "topic.create_script", "topic", topic_id, ip_id=ip_id, after={"script_id": script_id})
    return {"id": script_id}
