from uuid import uuid4

from sqlalchemy import select

from app.external.competitor import CompetitorDataset
from app.external.feishu import FeishuScript
from app.persistence import tables as db
from app.services.common import DomainError, add, audit, find_ref, payload_hash, store_ref, utc_naive


def reject_duplicate_keys(items):
    keys = [item.source_key for item in items]
    if len(keys) != len(set(keys)):
        raise DomainError(409, "DUPLICATE_SOURCE_KEY", "同一批次包含重复来源键。")


def import_one(connection, actor, provider, namespace, kind, key, payload, table, values):
    digest = payload_hash(payload)
    existing = find_ref(connection, actor, provider, namespace, kind, key)
    if existing:
        if existing["payload_hash"] != digest:
            raise DomainError(409, "IMPORT_CONFLICT", f"来源键已存在且内容不同：{key}")
        return existing["internal_id"], False

    internal_id = add(connection, table, actor, **values)
    store_ref(connection, actor, provider, namespace, kind, key, internal_id, digest)
    return internal_id, True


def import_feishu(connection, actor, records: list[FeishuScript]):
    actor.require_operator()
    reject_duplicate_keys(records)
    created = 0
    for row in records:
        ip_ref = find_ref(connection, actor, "feishu", "fixture-ip", "ip", row.ip_key)
        if ip_ref is None:
            raise DomainError(422, "UNKNOWN_IP_KEY", f"找不到测试 IP 映射：{row.ip_key}")

        ip_id = ip_ref["internal_id"]
        ip_exists = connection.scalar(select(db.ip.c.id).where(
            db.ip.c.id == ip_id, db.ip.c.seed_namespace == actor.seed_namespace,
        ))
        if ip_exists is None:
            raise DomainError(422, "UNKNOWN_IP_KEY", "来源映射未指向当前开发数据集。")
        _, inserted = import_one(
            connection, actor, "feishu", "mock-scripts", "script", row.source_key,
            row.model_dump(mode="json"), db.script, {
                "ip_id": ip_id, "created_by": actor.id, "title": row.title,
                "draft_content": row.content.model_dump(mode="json"),
                "status": "draft", "revision": 1,
            },
        )
        created += inserted

    counts = {"created": created, "skipped": len(records) - created}
    if created:
        audit(connection, actor, "import.feishu", "import_batch", str(uuid4()), after=counts)
    return counts


def import_competitor(connection, actor, dataset: CompetitorDataset, source: str):
    actor.require_operator()
    reject_duplicate_keys(dataset.accounts)
    reject_duplicate_keys(dataset.videos)
    namespace = f"p0-{source}-competitor"
    accounts = {}
    created_accounts = created_videos = 0

    for row in dataset.accounts:
        payload = row.model_dump(mode="json")
        account_id, created = import_one(
            connection, actor, "competitor", namespace, "benchmark_account", row.source_key,
            payload, db.benchmark_account, {
                **row.model_dump(exclude={"source_key"}), "maintainer_id": actor.id, "source": source,
            },
        )
        accounts[row.source_key] = account_id
        created_accounts += created

    for row in dataset.videos:
        account_id = accounts.get(row.account_key)
        if account_id is None:
            account_ref = find_ref(connection, actor, "competitor", namespace, "benchmark_account", row.account_key)
            if account_ref is None:
                raise DomainError(422, "UNKNOWN_ACCOUNT_KEY", f"找不到视频所属账号：{row.account_key}")
            account_id = account_ref["internal_id"]
        _, created = import_one(
            connection, actor, "competitor", namespace, "benchmark_video", row.source_key,
            row.model_dump(mode="json"), db.benchmark_video, {
                "account_id": account_id, "url": str(row.url), "views": row.views, "likes": row.likes,
                "comments": row.comments, "collected_at": utc_naive(row.collected_at), "source": source,
            },
        )
        created_videos += created

    counts = {
        "accounts_created": created_accounts, "accounts_skipped": len(dataset.accounts) - created_accounts,
        "videos_created": created_videos, "videos_skipped": len(dataset.videos) - created_videos,
    }
    if created_accounts or created_videos:
        audit(connection, actor, f"import.competitor_{source}", "import_batch", str(uuid4()), after=counts)
    return counts
