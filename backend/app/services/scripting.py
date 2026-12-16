from datetime import UTC, datetime
from unicodedata import normalize

from sqlalchemy import select, update

from app.persistence import tables as db
from app.services import materials
from app.services.common import DomainError, add, audit
from app.services.publication import lock_record

EDITABLE = ("draft", "changes_requested")
SCAN_FIELDS = (
    "content_provider", "construction_phase", "main_content", "opening", "middle", "ending",
    "cover_title_reference", "platform_copy", "alternative_titles", "video_tag_references",
)
RISK_ORDER = {"high": 0, "medium": 1, "low": 2}


def visibility(actor, column):
    if actor.roles.intersection({"operator", "owner"}):
        return column.is_not(None)
    return column.in_(actor.ip_ids if "author" in actor.roles else ())


def require_access(actor, ip_id, *, write=False):
    if not actor.can_read_ip(ip_id):
        raise DomainError(404, "NOT_FOUND", "记录不存在或超出当前 IP 权限。")
    if write and not actor.can_write_ip(ip_id):
        raise DomainError(403, "FORBIDDEN", "当前账号只能查看脚本。")


def require_revision(row, revision):
    if row["revision"] != revision:
        raise DomainError(409, "STALE_REVISION", "记录已被更新，请重新载入后操作。")


def script_record(connection, actor, script_id, *, write=False):
    if write:
        record = lock_record(connection, actor, db.script, script_id)
    else:
        record = connection.execute(select(db.script).where(
            db.script.c.id == script_id, db.script.c.seed_namespace == actor.seed_namespace,
        )).mappings().one_or_none()
        if record is None:
            raise DomainError(404, "NOT_FOUND", "找不到该脚本。")
    require_access(actor, record["ip_id"], write=write)
    return record


def scoped_ips(connection, actor):
    return [{**row, "can_write": actor.can_write_ip(row["id"])} for row in connection.execute(select(
        db.ip.c.id, db.ip.c.canonical_name, db.ip.c.status, db.ip.c.positioning,
        db.ip.c.voice, db.ip.c.audience, db.ip.c.avoid_topics, db.ip.c.must_topics, db.ip.c.weekly_minimum,
    ).where(db.ip.c.seed_namespace == actor.seed_namespace, visibility(actor, db.ip.c.id))
      .order_by(db.ip.c.canonical_name)).mappings()]


def script_list(connection, actor, q, status, ip_id):
    query = select(db.script.c.id, db.script.c.ip_id, db.script.c.title, db.script.c.status,
                   db.script.c.current_version_no, db.ip.c.canonical_name.label("ip_name")).join(
        db.ip, db.ip.c.id == db.script.c.ip_id,
    ).where(db.script.c.seed_namespace == actor.seed_namespace, db.ip.c.seed_namespace == actor.seed_namespace,
            visibility(actor, db.script.c.ip_id))
    if q:
        query = query.where(db.script.c.title.contains(q, autoescape=True))
    if status:
        query = query.where(db.script.c.status == status)
    if ip_id:
        query = query.where(db.script.c.ip_id == ip_id)
    return [dict(row) for row in connection.execute(query.order_by(
        db.script.c.created_at.desc(), db.script.c.title, db.script.c.id,
    )).mappings()]


def current_scan(connection, actor, script_id):
    row = connection.execute(select(
        db.compliance_check.c.id, db.compliance_check.c.scope, db.compliance_check.c.purpose,
        db.compliance_check.c.matches, db.compliance_check.c.outcome,
        db.compliance_check.c.draft_revision, db.word_set.c.version_no.label("word_version"),
    ).join(db.word_set, db.word_set.c.id == db.compliance_check.c.word_set_id).where(
        db.compliance_check.c.script_id == script_id,
        db.compliance_check.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.compliance_check.c.draft_revision.desc(), db.compliance_check.c.created_at.desc(), db.compliance_check.c.id.desc()).limit(1)).mappings().first()
    return dict(row) if row else None


def detail(connection, actor, script_id):
    row = script_record(connection, actor, script_id)
    reviews = connection.execute(select(
        db.review.c.action, db.review.c.reason, db.review.c.created_at,
        db.user.c.display_name, db.version.c.version_no,
    ).join(db.user, db.user.c.id == db.review.c.actor_id)
      .join(db.version, db.version.c.id == db.review.c.version_id).where(
        db.review.c.script_id == script_id, db.review.c.seed_namespace == actor.seed_namespace,
        db.user.c.seed_namespace == actor.seed_namespace, db.version.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.version.c.version_no.desc(), db.review.c.created_at.desc())).mappings().all()
    versions = connection.execute(select(
        db.version.c.id, db.version.c.version_no, db.version.c.title,
        db.version.c.content, db.version.c.submitted_at,
    ).where(db.version.c.script_id == script_id, db.version.c.seed_namespace == actor.seed_namespace)
     .order_by(db.version.c.version_no.desc())).mappings().all()
    plan = connection.execute(select(
        db.plan.c.id, db.plan.c.scheduled_at, db.plan.c.status,
    ).join(db.version, db.version.c.id == db.plan.c.version_id).where(
        db.version.c.script_id == script_id, db.version.c.version_no == row["current_version_no"],
        db.plan.c.seed_namespace == actor.seed_namespace, db.plan.c.status == "scheduled",
    ).limit(1)).mappings().first()
    draft_refs = materials.script_links(connection, actor, db.script_material, db.script_material.c.script_id, [script_id])
    snapshot_refs = materials.script_links(connection, actor, db.version_material, db.version_material.c.version_id,
                                          [version["id"] for version in versions])
    return {
        **row, "materials": draft_refs.get(script_id, []),
        "versions": [{**version, "materials": snapshot_refs.get(version["id"], [])} for version in versions],
        "reviews": [dict(review) for review in reviews],
        "check": current_scan(connection, actor, script_id),
        "plan": {**plan, "scheduled_at": plan["scheduled_at"].isoformat() + "Z"} if plan else None,
    }


def save_draft(connection, actor, draft, script_id=None):
    ip_id = str(draft.ip_id)
    require_access(actor, ip_id, write=True)
    values = {"ip_id": ip_id, "title": draft.title, "draft_content": draft.content.model_dump(mode="json")}
    if script_id is None:
        lock_record(connection, actor, db.ip, ip_id)
        key = add(connection, db.script, actor, **values, created_by=actor.id, status="draft", revision=1)
        materials.replace_script_links(connection, actor, key, ip_id, draft.materials)
        return key

    row = script_record(connection, actor, script_id, write=True)
    require_revision(row, draft.expected_revision)
    if row["status"] not in EDITABLE:
        raise DomainError(409, "SCRIPT_LOCKED", "当前状态不能编辑草稿。")
    if row["ip_id"] != ip_id:
        raise DomainError(409, "SCRIPT_IP_LOCKED", "已保存的脚本不能变更所属 IP。")
    links_changed = materials.replace_script_links(connection, actor, script_id, ip_id, draft.materials)
    if not links_changed and all(row[key] == value for key, value in values.items()):
        return script_id
    write_revision(connection, row, **values)
    return script_id


def write_revision(connection, row, **values):
    result = connection.execute(update(db.script).where(
        db.script.c.id == row["id"], db.script.c.revision == row["revision"],
    ).values(**values, revision=row["revision"] + 1))
    if result.rowcount != 1:
        raise DomainError(409, "STALE_REVISION", "脚本已被更新，请重新载入后操作。")


def current_word_set(connection, actor, scope):
    word_set = connection.execute(select(db.word_set.c.id, db.word_set.c.version_no).where(
        db.word_set.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.word_set.c.version_no.desc()).limit(1)).mappings().first()
    if word_set is None:
        raise DomainError(503, "WORD_SET_UNAVAILABLE", "未找到可用合规词库。")
    allowed = ("general", "local_ads") if scope == "local_ads" else ("general",)
    terms = connection.execute(select(db.word.c.term, db.word.c.normalized_term, db.word.c.risk,
                                      db.word.c.category, db.word.c.platform_scope).where(
        db.word.c.word_set_id == word_set["id"], db.word.c.seed_namespace == actor.seed_namespace,
        db.word.c.platform_scope.in_(allowed), db.word.c.enabled.is_(True),
    ).order_by(db.word.c.id)).mappings().all()
    if not any(term["platform_scope"] == "general" for term in terms):
        raise DomainError(409, "NO_GENERAL_TERMS", "请操盘手先在系统设置发布有效的通用词库。")
    return word_set, terms


def strings(values, prefix):
    if isinstance(values, str):
        yield prefix, normalize("NFKC", values).casefold()
    elif isinstance(values, dict):
        for key, value in values.items():
            yield from strings(value, f"{prefix}.{key}")
    elif isinstance(values, list):
        for index, value in enumerate(values, start=1):
            yield from strings(value, f"{prefix}.{index}")


def rule_hits(connection, actor, row, scope):
    word_set, terms = current_word_set(connection, actor, scope)
    content = {"title": row["title"], **{key: row["draft_content"].get(key) for key in SCAN_FIELDS}}
    matches = []
    for field, body in strings(content, ""):
        for term in terms:
            normalized = normalize("NFKC", term["normalized_term"]).casefold()
            if normalized and normalized in body:
                matches.append({"field": field.lstrip("."), "term": term["term"], "risk": term["risk"],
                                "category": term["category"], "platform_scope": term["platform_scope"]})
    matches.sort(key=lambda match: (RISK_ORDER[match["risk"]], match["field"], match["term"]))
    return word_set, matches


def assess(connection, actor, row, scope, medium_reason=""):
    word_set, hits = rule_hits(connection, actor, row, scope)
    matches = [{key: hit[key] for key in ("field", "term", "risk")} for hit in hits]
    risks = {match["risk"] for match in matches}
    outcome = "blocked" if "high" in risks else "needs_reason" if "medium" in risks and not medium_reason else "clear"
    return word_set, matches, outcome


def scan(connection, actor, row, scope, *, purpose="preview", medium_reason=""):
    word_set, matches, outcome = assess(connection, actor, row, scope, medium_reason)
    check_id = add(connection, db.compliance_check, actor, script_id=row["id"], word_set_id=word_set["id"],
                   actor_id=actor.id, draft_revision=row["revision"], scope=scope, purpose=purpose,
                   outcome=outcome, matches=matches, medium_reason=medium_reason or None)
    return {"id": check_id, "word_version": word_set["version_no"], "scope": scope, "purpose": purpose,
            "outcome": outcome, "matches": matches, "draft_revision": row["revision"]}


def command(connection, actor, script_id, body):
    row = script_record(connection, actor, script_id, write=True)
    require_revision(row, body.expected_revision)
    action = body.action
    state = row["status"]
    if action == "submit":
        if state not in EDITABLE:
            raise DomainError(409, "STATE_CONFLICT", "仅草稿和退回脚本可以提交。")
        if not (row["draft_content"].get("main_content") or "").strip():
            raise DomainError(422, "MAIN_CONTENT_REQUIRED", "请填写主体内容后提交。")
        check = scan(connection, actor, row, body.scope, purpose="submission", medium_reason=body.medium_reason)
        if check["outcome"] != "clear":
            audit(connection, actor, "script.submit_blocked", "script", script_id, ip_id=row["ip_id"],
                  after={"check_id": check["id"], "outcome": check["outcome"]})
            return check
        version_no = (row["current_version_no"] or 0) + 1
        version_id = add(connection, db.version, actor, script_id=script_id, version_no=version_no,
                         title=row["title"], content=row["draft_content"], submitted_by=actor.id,
                         submitted_at=datetime.now(UTC).replace(tzinfo=None))
        refs = connection.execute(select(db.script_material.c.material_id, db.script_material.c.usage_position)
            .where(db.script_material.c.script_id == script_id, db.script_material.c.seed_namespace == actor.seed_namespace)
        ).mappings()
        for ref in refs:
            connection.execute(db.version_material.insert().values(
                version_id=version_id, material_id=ref["material_id"], usage_position=ref["usage_position"],
                seed_namespace=actor.seed_namespace,
            ))
        connection.execute(update(db.compliance_check).where(db.compliance_check.c.id == check["id"])
                           .values(version_id=version_id))
        write_revision(connection, row, status="pending_review", current_version_no=version_no)
        audit(connection, actor, "script.submit", "script_version", version_id, ip_id=row["ip_id"],
              after={"version_no": version_no, "check_id": check["id"]})
        return None

    expected = "approved" if action == "revise" else "pending_review"
    if action in ("approve", "return"):
        actor.require_operator()
    if state != expected:
        raise DomainError(409, "STATE_CONFLICT", "当前状态不允许该操作。")
    if action in ("return", "revise") and not body.reason:
        raise DomainError(422, "REASON_REQUIRED", "请填写退回或复修原因。")
    version_id = connection.scalar(select(db.version.c.id).where(
        db.version.c.script_id == script_id, db.version.c.version_no == row["current_version_no"],
        db.version.c.seed_namespace == actor.seed_namespace,
    ))
    if version_id is None:
        raise DomainError(409, "MISSING_VERSION", "找不到对应的脚本快照。")
    target = {"approve": "approved", "return": "changes_requested", "revise": "draft"}[action]
    review_id = add(connection, db.review, actor, script_id=script_id, version_id=version_id,
                    actor_id=actor.id, from_status=state, to_status=target, action=action, reason=body.reason or None)
    write_revision(connection, row, status=target)
    audit(connection, actor, f"script.{action}", "script_review", review_id, ip_id=row["ip_id"],
          before={"status": state}, after={"status": target, "version_id": version_id})
    return None
