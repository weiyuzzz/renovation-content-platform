from unicodedata import normalize

from sqlalchemy import select

from app.persistence import tables as db
from app.services.common import DomainError, add, audit


def word_versions(connection, actor):
    return [dict(row) for row in connection.execute(select(
        db.word_set.c.id, db.word_set.c.version_no, db.word_set.c.created_at,
    ).where(db.word_set.c.seed_namespace == actor.seed_namespace)
      .order_by(db.word_set.c.version_no.desc())).mappings()]


def terms_at(connection, actor, version_no):
    version = connection.scalar(select(db.word_set.c.id).where(
        db.word_set.c.seed_namespace == actor.seed_namespace, db.word_set.c.version_no == version_no,
    ))
    if version is None:
        raise DomainError(404, "WORD_VERSION_NOT_FOUND", "找不到该词库版本。")
    return [dict(row) for row in connection.execute(select(
        db.word.c.term, db.word.c.risk, db.word.c.category, db.word.c.platform_scope, db.word.c.enabled,
    ).where(db.word.c.word_set_id == version, db.word.c.seed_namespace == actor.seed_namespace)
      .order_by(db.word.c.platform_scope, db.word.c.risk, db.word.c.term)).mappings()]


def publish(connection, actor, expected_version, terms, restore_version):
    actor.require_operator()
    # Lock the permanent first revision so all publishers serialize, even as the latest version changes.
    scope = db.word_set.c.seed_namespace == actor.seed_namespace
    first = connection.scalar(select(db.word_set.c.id).where(scope)
                              .order_by(db.word_set.c.version_no).limit(1).with_for_update())
    if first is None:
        raise DomainError(503, "WORD_SET_UNAVAILABLE", "未找到可用合规词库。")
    latest = connection.scalar(select(db.word_set.c.version_no).where(scope)
                               .order_by(db.word_set.c.version_no.desc()).limit(1).with_for_update())
    if expected_version != latest:
        raise DomainError(409, "STALE_WORD_VERSION", "词库已更新，请重新载入后再发布。")

    source_terms = terms_at(connection, actor, restore_version) if restore_version is not None else terms
    rows = []
    keys = set()
    for term in source_terms:
        text = normalize("NFKC", term["term"]).casefold()
        if not text.strip() or len(text) > 160:
            raise DomainError(422, "INVALID_TERM", "规范化后的词条长度须为 1–160 字符。")
        key = (text, term["platform_scope"])
        if key in keys:
            raise DomainError(422, "DUPLICATE_TERM", "同一适用范围内存在重复词条。")
        keys.add(key)
        rows.append({**term, "normalized_term": text})

    if not any(row["enabled"] and row["platform_scope"] == "general" for row in rows):
        raise DomainError(422, "NO_GENERAL_TERMS", "须保留至少一个启用的通用词条。")
    version_no = latest + 1
    version_id = add(connection, db.word_set, actor, version_no=version_no, created_by=actor.id)
    for row in rows:
        add(connection, db.word, actor, word_set_id=version_id, **row)
    action = "compliance.restore" if restore_version is not None else "compliance.publish"
    audit(connection, actor, action, "word_set", version_id, before={"version_no": latest}, after={
        "version_no": version_no, "term_count": len(rows), "restored_from": restore_version,
    })
    return {"word_version": version_no}
