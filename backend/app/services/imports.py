from collections import Counter
from uuid import uuid4

from pydantic import ValidationError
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


def feishu_ip(connection, actor, ip_key):
    if actor.seed_namespace is None:
        # The normalized import format is portable between isolated databases.
        profile = connection.execute(select(db.ip.c.id, db.ip.c.canonical_name).where(
            db.ip.c.canonical_name == ip_key, db.ip.c.seed_namespace.is_(None),
        )).first()
        return profile.id if profile and profile.canonical_name == ip_key else None
    reference = find_ref(connection, actor, "feishu", "fixture-ip", "ip", ip_key)
    if reference is None:
        return None
    return connection.scalar(select(db.ip.c.id).where(
        db.ip.c.id == reference["internal_id"], db.ip.c.seed_namespace == actor.seed_namespace,
    ))


def script_payload(row, ip_id, actor):
    payload = row.model_dump(mode="json")
    if actor.seed_namespace is None:
        payload["ip_key"] = ip_id
    return payload


def preflight_feishu(connection, actor, records, namespace):
    actor.require_operator()
    keys = Counter(row.get("source_key") for row in records
                   if isinstance(row, dict) and isinstance(row.get("source_key"), str))
    results, validated = [], []
    for index, raw in enumerate(records, start=1):
        result = {"row": index, "source_key": None, "ip_id": None, "status": "ready", "issues": []}
        results.append(result)
        try:
            row = FeishuScript.model_validate(raw)
        except ValidationError as error:
            # Keep reports portable without copying source data or cell values.
            result["status"] = "error"
            result["issues"] = [
                {"field": ".".join(map(str, issue["loc"])), "code": issue["type"]}
                for issue in error.errors(include_input=False)
            ]
            continue
        for field in ("source_key", "ip_key", "title"):
            value = getattr(row, field)
            if not value.strip() or (field != "title" and value.strip() != value):
                result["issues"].append({"field": field, "code": "INVALID_TEXT"})
        validated.append(row)
        result["source_key"] = row.source_key
        ip_id = feishu_ip(connection, actor, row.ip_key)
        result["ip_id"] = ip_id
        existing = find_ref(connection, actor, "feishu", namespace, "script", row.source_key)
        if keys[row.source_key] > 1:
            result["issues"].append({"field": "source_key", "code": "DUPLICATE_SOURCE_KEY"})
        if ip_id is None:
            result["issues"].append({"field": "ip_key", "code": "UNKNOWN_IP_KEY"})
        if existing and existing["payload_hash"] != payload_hash(script_payload(row, ip_id, actor)):
            result["issues"].append({"field": "source_key", "code": "IMPORT_CONFLICT"})
        result["status"] = "error" if result["issues"] else "skipped" if existing else "ready"

    counts = Counter(row["status"] for row in results)
    by_ip = {}
    for row in results:
        if row["ip_id"]:
            key = row["ip_id"]
            summary = by_ip.setdefault(key, {"ip_id": key, "ready": 0, "skipped": 0, "error": 0})
            summary[row["status"]] += 1
    return {"counts": {state: counts[state] for state in ("ready", "skipped", "error")},
            "rows": results, "by_ip": list(by_ip.values())}, validated


def import_feishu(connection, actor, records: list[FeishuScript], *, namespace="mock-scripts"):
    actor.require_operator()
    reject_duplicate_keys(records)
    created = 0
    for row in records:
        ip_id = feishu_ip(connection, actor, row.ip_key)
        if ip_id is None:
            raise DomainError(422, "UNKNOWN_IP_KEY", f"找不到 IP 映射：{row.ip_key}")
        _, inserted = import_one(
            connection, actor, "feishu", namespace, "script", row.source_key,
            script_payload(row, ip_id, actor), db.script, {
                "ip_id": ip_id, "created_by": actor.id, "title": row.title,
                "draft_content": row.content.model_dump(mode="json"),
                "status": "draft", "revision": 1,
            },
        )
        created += inserted

    counts = {"created": created, "skipped": len(records) - created}
    if created:
        audit(connection, actor, "import.feishu", "import_batch", str(uuid4()),
              after={**counts, "namespace": namespace})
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
