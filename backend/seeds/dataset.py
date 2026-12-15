from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

from app.persistence import tables as db
from mocks.competitor import MockCompetitorReader
from mocks.content import example_script
from mocks.media_catalog import MEDIA_DIR, MEDIA_TYPES

NAMESPACE = UUID("2f61cdf8-b007-4378-9cc6-a7ab07012d9f")
EPOCH = datetime(2026, 7, 1, 9)
ROLE_NAMES = {
    "owner": "老板",
    "operator": "操盘手",
    "author": "编导",
    "advertiser": "投放",
    "lead_staff": "客资",
}
EMPLOYEE_ROLES = ("operator", "owner", "author", "author", "advertiser", "lead_staff",
                  "author", "author", "operator", "author")
ASSETS = tuple(MEDIA_TYPES.items())


def fixture_id(kind: str, number: int | str) -> str:
    return str(uuid5(NAMESPACE, f"{kind}:{number}"))


def fixture_time(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def dataset_tables():
    # Operational state (including key rotation) is never counted, seeded or reset.
    return [table for table in db.metadata.sorted_tables if "seed_namespace" in table.c]


def build_rows():
    rows = {table: [] for table in dataset_tables()}
    actor = fixture_id("user", 1)

    def add(table, number=None, **values):
        if number is not None:
            values["id"] = fixture_id(table.name, number)
        rows[table].append(values)
        return values.get("id")

    def link(provider, namespace, kind, external_id, internal_id):
        add(db.external_ref, f"{provider}/{namespace}/{kind}/{external_id}", provider=provider,
            namespace=namespace, object_type=kind, external_id=external_id,
            internal_id=internal_id, payload_hash=None)

    def log(action, object_type, object_id, ip_id=None, after=None, actor_id=actor):
        add(db.audit, f"{action}/{object_id}", actor_id=actor_id, ip_id=ip_id,
            object_type=object_type, object_id=object_id, action=action, outcome="success",
            before_json=None, after_json=after, reason=None,
            request_id=fixture_id("request", f"{action}/{object_id}"))

    roles = {code: add(db.role, code, code=code, name=name) for code, name in ROLE_NAMES.items()}
    for index, code in enumerate(EMPLOYEE_ROLES, start=1):
        user_id = fixture_id("user", index)
        add(db.user, id=user_id, username=f"mock_staff_{index:02d}",
            display_name=f"【测试】员工 {index:02d}", password_hash=None, enabled=index != 10)
        add(db.user_role, user_id=user_id, role_id=roles[code])

    ips = []
    accounts = []
    ip_owners = [fixture_id("user", index) for index in (3, 4, 7, 8)]
    for index in range(1, 12):
        owner_id = ip_owners[(index - 1) % len(ip_owners)]
        ip_id = add(db.ip, index, canonical_name=f"【测试】装修 IP {index:02d}",
                    positioning="工地巡检与装修知识", voice="客观口述",
                    audience="准备开工的业主", avoid_topics=["客户个人信息"],
                    must_topics=["工序与施工阶段"], owner_id=owner_id,
                    status={10: "incubating", 11: "paused"}.get(index, "active"),
                    weekly_minimum=None if index == 10 else 2)
        ips.append(ip_id)
        add(db.ip_grant, user_id=owner_id, ip_id=ip_id)
        account_id = add(db.platform_account, index, ip_id=ip_id, platform="douyin",
                         handle=f"mock-douyin-ip-{index:02d}", active=True)
        accounts.append(account_id)
        link("feishu", "fixture-ip", "ip", f"mock-ip-{index:02d}", ip_id)

    competitor = MockCompetitorReader().read_dataset()
    benchmark_accounts = {}
    for entry in competitor.accounts:
        account_id = add(db.benchmark_account, entry.source_key, platform=entry.platform,
                         name=entry.name, follower_count=entry.follower_count,
                         direction=entry.direction, notes=entry.notes, maintainer_id=actor, source="seed")
        benchmark_accounts[entry.source_key] = account_id
        link("competitor", "seed-benchmark", "benchmark_account", entry.source_key, account_id)

    topics = []
    for index, entry in enumerate(competitor.videos, start=1):
        benchmark_id = add(db.benchmark_video, index, account_id=benchmark_accounts[entry.account_key],
                           url=str(entry.url), views=entry.views, likes=entry.likes, comments=entry.comments,
                           collected_at=fixture_time(entry.collected_at), source="seed")
        link("competitor", "seed-benchmark", "benchmark_video", entry.source_key, benchmark_id)
        if index <= 50:
            target_ip = ips[(index - 1) % len(ips)]
            analysis_id = add(db.analysis, index, video_id=benchmark_id, target_ip_id=target_ip,
                              author_id=actor, hook_type="现场问题", structure=["现象", "步骤", "小结"],
                              tempo="快开头、正常演示", conversion_action="收藏步骤提示",
                              conclusion="提取叙事结构，使用原创实拍素材。")
            topics.append(add(db.topic, index, analysis_id=analysis_id, target_ip_id=target_ip,
                              title=f"【测试】装修拆解选题 {index:02d}", description=None if index % 7 == 0 else "原创拍摄练习",
                              status=("pending", "scheduled", "discarded")[index % 3]))

    material_ids = {}
    for index in range(1, 51):
        asset_name, mime = ASSETS[(index - 1) % len(ASSETS)]
        ip_id = ips[(index - 1) % len(ips)]
        ready = index <= 3
        material_id = add(
            db.material, index, ip_id=ip_id, kind=("image", "cover", "video")[(index - 1) % 3],
            filename=asset_name if ready else f"mock-metadata-{index:02d}",
            mime=mime, bytes=(MEDIA_DIR / asset_name).stat().st_size if ready else None,
            provider="fixture", object_key=asset_name if ready else None,
            processing_state="ready" if ready else ("failed" if index % 8 == 0 else "metadata_only"),
        )
        for label in (("施工现场", "现场记录"), ("封面参考",), ("施工现场", "工地巡检"))[(index - 1) % 3]:
            add(db.material_tag, material_id=material_id, label=label)
        material_ids.setdefault(ip_id, material_id)

    used_versions = []
    for index in range(1, 101):
        ip_id = ips[(index - 1) % len(ips)]
        creator = ip_owners[((index - 1) % len(ips)) % len(ip_owners)]
        returned = index % 5 == 0
        published = index <= 22 and not returned
        status = ("published" if published else "changes_requested" if returned else "approved") if index <= 30 else "draft"
        title = f"【测试】标准脚本 {index:03d}"
        body = example_script(index).model_dump(mode="json")
        script_id = add(db.script, index, ip_id=ip_id, topic_id=topics[index - 1] if index <= 50 else None,
                        created_by=creator, title=title, draft_content=body,
                        status=status, current_version_no=1 if index <= 30 else None, revision=1)
        if index <= 50:
            add(db.script_material, script_id=script_id, material_id=material_ids[ip_id], usage_position="开头")
        if index <= 30:
            version_id = add(db.version, index, script_id=script_id, version_no=1, title=title,
                             content=body, submitted_by=creator, submitted_at=EPOCH + timedelta(hours=index))
            add(db.version_material, version_id=version_id, material_id=material_ids[ip_id], usage_position="开头")
            action, result = ("return", "changes_requested") if returned else ("approve", "approved")
            review_id = add(db.review, index, script_id=script_id, version_id=version_id, actor_id=actor,
                            from_status="pending_review", to_status=result, action=action,
                            reason="【测试】补充施工阶段说明" if returned else None)
            log("script.submit", "script_version", version_id, ip_id, {"version_no": 1}, creator)
            log(f"script.{action}", "script_review", review_id, ip_id, {"state": result})
            if published:
                used_versions.append((ip_id, version_id, accounts[(index - 1) % len(ips)]))

    for index in range(1, 101):
        ip_id, version_id, account_id = used_versions[(index - 1) % len(used_versions)]
        time = EPOCH + timedelta(days=index, hours=3)
        plan_id = add(db.plan, index, version_id=version_id, ip_id=ip_id, scheduled_at=time,
                      status="published", revision=2)
        external_id = f"mock-douyin-video-{index:03d}"
        video_id = add(db.video, index, plan_id=plan_id, platform_account_id=account_id,
                       registered_by=actor, url=f"https://douyin.example/mock/{index:03d}",
                       published_at=time + timedelta(minutes=12), source="seed")
        link("douyin", account_id, "video", external_id, video_id)
        log("publication.register", "published_video", video_id, ip_id, {"source": "seed"})
        for milestone in (1, 3, 7):
            metric_id = add(db.metric, f"{index}/{milestone}", video_id=video_id, recorded_by=actor,
                            milestone=milestone, observed_at=time + timedelta(days=milestone, hours=1),
                            views=None if index % 13 == 0 and milestone == 3 else index * 170 * milestone,
                            likes=None if index % 9 == 0 else index * 8 * milestone,
                            comments=0 if index % 5 == 0 else index % 19,
                            completion_rate=None if index % 4 == 0 else 0.37250, source="seed")
            log("playback.record", "video_metric_snapshot", metric_id, ip_id, {"milestone": milestone})

    word_set_id = add(db.word_set, 1, version_no=1, created_by=actor)
    for index, (risk, category, term, scope) in enumerate((
        ("high", "absolute", "测试最高承诺", "general"),
        ("high", "promise", "测试永久保证", "local_ads"),
        ("high", "competitor", "测试贬低同业", "general"),
        ("medium", "absolute", "测试排名领先", "general"),
        ("medium", "promise", "测试保证交付", "local_ads"),
        ("medium", "competitor", "测试同业对比", "general"),
        ("low", "absolute", "测试优先选择", "general"),
        ("low", "promise", "测试长期维护", "local_ads"),
        ("low", "competitor", "测试横向比较", "general"),
    ), start=1):
        word_id = add(db.word, index, word_set_id=word_set_id, term=term, normalized_term=term,
                      risk=risk, category=category, platform_scope=scope)
        log("compliance.term_create", "forbidden_word", word_id, after={"risk": risk, "scope": scope})

    return rows
