"""Rehearsal-only operations. Normal business services own every state transition."""
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select

from app.contracts.script import ScriptCommand
from app.external.douyin import PlaybackEntry, PublicationEntry
from app.external.feishu import FeishuNotice
from app.external.trial_readers import BEIJING
from app.persistence import tables as db
from app.services import campaigns, external_preview, imports, leads, publication, scripting, spend, trial_files
from app.services.common import DomainError, find_ref, payload_hash, store_ref, utc_naive
from app.services.observation import valid_observation


def video_row(conn, actor, row, seen):
    handle, key = row.get("抖音号"), row.get("作品ID")
    if not isinstance(handle, str) or not isinstance(key, str) or not handle.strip() or not key.strip():
        raise ValueError()
    handle, key = handle.strip(), key.strip()
    if len(handle) > 150 or len(key) > 191:
        raise ValueError()
    if not isinstance(row.get("采集时间"), str) or len(row["采集时间"]) < 16:
        raise ValueError()
    observed = datetime.fromisoformat(row["采集时间"])
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=BEIJING)
    if any(isinstance(row.get(name), bool) for name in ("播放量", "点赞数", "评论数")):
        raise ValueError()
    sample = PlaybackEntry(observed_at=observed, views=row.get("播放量"),
                           likes=None if row.get("点赞数") == "" else row.get("点赞数"),
                           comments=None if row.get("评论数") == "" else row.get("评论数"))
    if sample.views is None:
        raise ValueError()
    result = {"title": f"{handle} · {key}", "detail": f"{observed.astimezone(BEIJING):%Y-%m-%d} · {sample.views} 次播放",
              "status": "unmatched"}
    account = db.platform_account
    account_id = conn.scalar(select(account.c.id).where(
        account.c.seed_namespace == actor.seed_namespace, account.c.platform == "douyin", account.c.handle == handle))
    ref = find_ref(conn, actor, "douyin", account_id, "video", key) if account_id else None
    if not ref:
        return result, None
    v = db.video
    published = conn.scalar(select(v.c.published_at).where(
        v.c.id == ref["internal_id"], v.c.platform_account_id == account_id, v.c.seed_namespace == actor.seed_namespace))
    if not published:
        return result, None
    observed_at = utc_naive(observed)
    milestone = (observed.astimezone(BEIJING).date() - (published + timedelta(hours=8)).date()).days
    if milestone not in (1, 3, 7) or not valid_observation(
            published, observed_at, milestone, datetime.now(UTC).replace(tzinfo=None)):
        return dict(result, status="outside"), None
    target = ref["internal_id"], milestone
    result["detail"] += f" · 第 {milestone} 日"
    if target in seen:
        return dict(result, status="duplicate"), None
    seen.add(target)
    if conn.scalar(select(db.metric.c.id).where(db.metric.c.video_id == target[0], db.metric.c.milestone == target[1])):
        return dict(result, status="exists"), None
    return dict(result, status="ready", video_id=target[0]), (*target, sample)


def inspect_rows(conn, actor, provider, namespace, rows, *, apply=False, mode="file"):
    actor.require_operator()
    if not rows or len(rows) > trial_files.LIMIT:
        raise DomainError(422, "EMPTY", "请提供 1 至 100 条记录。")
    items, pending = [], []
    if provider == "feishu":
        records = trial_files.drafts(rows)
        report, drafts = imports.preflight_feishu(conn, actor, records, namespace)
        for record, check in zip(records, report["rows"], strict=True):
            issues = [issue["code"] for issue in check["issues"]]
            status = check["status"]
            if "UNKNOWN_IP_KEY" in issues:
                status = "unknown_ip"
            elif "IMPORT_CONFLICT" in issues:
                status = "conflict"
            items.append(dict(title=record["title"], detail=record["ip_key"], status=status, ip_id=check["ip_id"]))
        blocked = bool(report["counts"]["error"])
        if apply and not blocked:
            imports.import_feishu(conn, actor, drafts, namespace=namespace)
    else:
        seen = set()
        for row in rows:
            try:
                result, target = video_row(conn, actor, row, seen)
            except (TypeError, ValueError, OverflowError, KeyError, ValidationError):
                result, target = dict(title="格式错误", detail="请核对账号、作品ID、时间及播放量", status="error"), None
            items.append(result)
            if target:
                pending.append(target)
        blocked = any(item["status"] in ("duplicate", "error") for item in items)
        if apply and not blocked:
            for video_id, milestone, sample in pending:
                publication.record_playback(conn, actor, video_id, milestone, sample, source="trial_" + mode)
    count = sum(row["status"] == "ready" for row in items)
    if apply and (blocked or not count):
        raise DomainError(409, "STALE", "该批次已处理或数据有变化，请重新预检。")
    return dict(items=items, ready=count, blocked=blocked)


DEMO_REF = ("trial", "chain-v1", "script", "home-tour")
DAY = date(2025, 9, 20)


def demo(conn, actor, settings):
    from app.api.profiles import ProfileInput, save_profile
    from mocks.feishu import MockFeishuScriptReader
    from mocks.growth import MockGrowthReader

    actor.require_operator()
    reader = MockGrowthReader()
    notice = reader.preview(FeishuNotice(recipient=reader.read_identity(), event="script.approved",
                                         script_ref="home-tour", version=1))
    saved = find_ref(conn, actor, *DEMO_REF)
    if saved:
        return dict(script_id=saved["internal_id"], notice=notice, replayed=True)
    vault = leads.Vault(settings, conn)
    contact, = reader.read_contacts("mock-corp", DAY)
    if conn.scalar(select(db.lead.c.id).where(db.lead.c.phone_digest == vault.digest(contact.phone.get_secret_value()))):
        raise DomainError(409, "DEMO_COLLISION", "样例号码已占用，请在新的演练目录中运行。")
    profile = save_profile(conn, actor, ProfileInput(
        canonical_name="接入演练 · 工地走访", positioning="施工验收", voice="口语化", audience="装修业主",
        avoid_topics=[], must_topics=["施工"], owner_id=None, status="active", weekly_minimum=1,
        douyin_handle="mock-account"))
    account = conn.scalar(select(db.platform_account.c.id).where(db.platform_account.c.ip_id == profile["id"]))
    draft = MockFeishuScriptReader().read_scripts()[0].model_copy(update={
        "ip_key": profile["canonical_name"], "title": "【模拟】工地走访与验收"})
    imports.import_feishu(conn, actor, [draft], namespace="trial-feishu")
    script = find_ref(conn, actor, "feishu", "trial-feishu", "script", draft.source_key)["internal_id"]
    blocked = scripting.command(conn, actor, script, ScriptCommand(action="submit", expected_revision=1))
    if blocked:
        raise DomainError(422, "BLOCKED", "模拟脚本触发当前合规规则，演练已回滚。")
    scripting.command(conn, actor, script, ScriptCommand(action="approve", expected_revision=2))
    version = conn.scalar(select(db.version.c.id).where(db.version.c.script_id == script))
    published = datetime(2025, 9, 20, 12, tzinfo=BEIJING)
    schedule = publication.schedule(conn, actor, version, published)
    video = publication.register(conn, actor, schedule["id"], PublicationEntry(
        platform_account_id=account, external_video_id="mock-video", url="https://douyin.example/mock-video",
        published_at=published, advertise=True), source="mock")
    sample = reader.read_video_metrics("mock-account", "mock-video")
    for day, factor in [(1, 1), (3, 3), (7, 7)]:
        observation = sample.model_copy(update={"observed_at": published + timedelta(days=day),
                                                "views": sample.views * factor, "likes": day * 2})
        publication.record_playback(conn, actor, video["id"], day, observation, source="mock")
    name = "【模拟】工地走访 · 本地推"
    plan = campaigns.create(conn, actor, campaigns.Campaign(
        name=name, area="演练区", budget="500.00", video_id=video["id"], platform="抖音本地推",
        starts=DAY, ends=DAY + timedelta(days=7)))
    entry, = external_preview.spend_entries(reader.read_daily("mock-advertiser", DAY),
                                            {("mock-advertiser", "mock-campaign"): name})
    spend.process(conn, actor, ({2: entry}, {}), entry.model_dump_json().encode(), preview=False, expected=None)
    event, data = external_preview.contact_entry(contact, {("mock-corp", "mock-event"): UUID(plan["id"])})
    lead, touch = leads.capture_touch(conn, actor, data, vault)
    store_ref(conn, actor, "trial", "wecom", "lead_touch", event, touch, None)
    leads.follow(conn, actor, lead["id"], leads.Follow(
        stage="签约", valid=True, staff="模拟顾问", designer="模拟设计师", amount="10000",
        signed_on=DAY + timedelta(days=4), revision=lead["revision"]), vault)
    store_ref(conn, actor, *DEMO_REF, script, payload_hash({"version": 1}))
    return dict(script_id=script, notice=notice, replayed=False)


def callback(conn, actor, settings, scenario):
    """Synthetic events can only target the existing demo chain."""
    from app.external.wecom import WeComContact

    saved = find_ref(conn, actor, *DEMO_REF)
    plan = conn.scalar(select(db.campaign.c.id).join(db.video).join(db.plan).join(db.version).where(
        db.version.c.script_id == saved["internal_id"], db.video.c.source == "mock",
        db.campaign.c.name == "【模拟】工地走访 · 本地推")) if saved else None
    if not plan:
        raise DomainError(409, "CHAIN_REQUIRED", "请先生成全流程样例，并保留原投放计划。")
    repeat = scenario == "return"
    row = WeComContact(corp_id="mock-corp", external_userid="synthetic-02",
                       event_id="visit-2" if repeat else "visit-1",
                       occurred_at=datetime(2025, 9, 22 if repeat else 21, 12, tzinfo=BEIJING),
                       phone=None if scenario == "missing" else "13900000089", name="模拟回访",
                       source="私信" if repeat or scenario == "conflict" else "表单")
    event, data = external_preview.contact_entry(row, {(row.corp_id, row.event_id): UUID(plan)})
    digest = payload_hash(dict(plan=plan, source=row.source, day=str(data.day), user=row.external_userid))
    ref = ("trial", "wecom", "lead_touch")
    prior = find_ref(conn, actor, *ref, event)
    if prior:
        if prior["payload_hash"] != digest:
            raise DomainError(409, "EVENT_CONFLICT", "同一事件内容发生变化，已拒绝覆盖。")
        return "replayed"
    if scenario == "conflict":
        raise DomainError(409, "FIRST_REQUIRED", "请先模拟首次到访。")
    vault = leads.Vault(settings, conn)
    existing = conn.scalar(select(db.lead.c.id).where(db.lead.c.phone_digest == vault.digest(data.phone)))
    if repeat:
        first = find_ref(conn, actor, *ref, payload_hash(dict(provider="wecom", corp=row.corp_id, event="visit-1")))
        if not first or not existing or conn.scalar(select(db.touch.c.lead_id).where(
                db.touch.c.id == first["internal_id"])) != existing:
            raise DomainError(409, "FIRST_REQUIRED", "请先模拟首次到访并核对样例归属。")
    elif existing:
        raise DomainError(409, "DEMO_COLLISION", "样例号码已占用，请改用新演练目录。")
    _, touch = leads.capture_touch(conn, actor, data, vault)
    store_ref(conn, actor, *ref, event, touch, digest)
    return "merged" if repeat else "created"
