from collections import defaultdict
from unicodedata import normalize

from sqlalchemy import delete, func, or_, select, union

from app.persistence import tables as db
from app.services.common import DomainError, audit


def labels(values):
    normalized = sorted({normalize("NFKC", value).casefold().strip() for value in values})
    if any(not value or len(value) > 50 for value in normalized):
        raise DomainError(422, "INVALID_TAG", "素材标签须为 1 到 50 个字符。")
    return normalized


def can_open(row):
    return row["archived_at"] is None and row["processing_state"] == "ready" and bool(row["object_key"])


def describe(row):
    prefix = "/api/v1/mock/workspace" if row["seed_namespace"] else "/api/v1/workspace"
    root = f"{prefix}/materials/{row['id']}"
    readable = can_open(row)
    return {
        "id": row["id"], "ip_id": row["ip_id"], "kind": row["kind"], "filename": row["filename"],
        "mime": row["mime"], "bytes": row["bytes"], "state": row["processing_state"],
        "archived": row["archived_at"] is not None, "provider": row["provider"],
        "file_url": f"{root}/file" if readable else None,
        "thumbnail_url": f"{root}/thumbnail" if readable else None,
    }


def tags_for(connection, actor, ids):
    rows = connection.execute(select(db.material_tag.c.material_id, db.material_tag.c.label).where(
        db.material_tag.c.material_id.in_(ids), db.material_tag.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.material_tag.c.label))
    result = defaultdict(list)
    for material_id, label in rows:
        result[material_id].append(label)
    return result


def save_labels(connection, actor, material_id, values):
    new = labels(values)
    old = tags_for(connection, actor, [material_id])[material_id]
    if old != new:
        connection.execute(delete(db.material_tag).where(
            db.material_tag.c.material_id == material_id, db.material_tag.c.seed_namespace == actor.seed_namespace,
        ))
        if new:
            connection.execute(db.material_tag.insert(), [
                {"material_id": material_id, "label": label, "seed_namespace": actor.seed_namespace}
                for label in new
            ])
    return old, new


def script_links(connection, actor, table, owner, reference_ids):
    if not reference_ids:
        return {}
    rows = connection.execute(select(owner, table.c.usage_position, *db.material.c).join(
        db.material, db.material.c.id == table.c.material_id,
    ).where(
        owner.in_(reference_ids), table.c.seed_namespace == actor.seed_namespace,
        db.material.c.seed_namespace == actor.seed_namespace,
    ).order_by(db.material.c.filename, db.material.c.id)).mappings()
    result = defaultdict(list)
    for row in rows:
        if actor.can_read_ip(row["ip_id"]):
            result[row[owner]].append({**describe(row), "material_id": row["id"], "usage_position": row["usage_position"]})
    return result


def replace_script_links(connection, actor, script_id, ip_id, references):
    if references is None:
        return False
    new = {str(link.material_id): link.usage_position or None for link in references}
    if len(new) != len(references):
        raise DomainError(422, "DUPLICATE_MATERIAL", "同一个素材只能引用一次。")
    table = db.script_material
    scope = (table.c.script_id == script_id, table.c.seed_namespace == actor.seed_namespace)
    old = dict(connection.execute(select(table.c.material_id, table.c.usage_position).where(*scope)).all())
    if old == new:
        return False
    if new:
        records = connection.execute(select(db.material).where(
            db.material.c.id.in_(new), db.material.c.ip_id == ip_id,
            db.material.c.seed_namespace == actor.seed_namespace,
        ).order_by(db.material.c.id).with_for_update()).mappings().all()
        if len(records) != len(new) or any(record["id"] not in old and not can_open(record) for record in records):
            raise DomainError(422, "INVALID_MATERIAL", "请选择当前 IP 下有可用文件的素材。")
    connection.execute(delete(table).where(*scope))
    if new:
        connection.execute(table.insert(), [
            {"script_id": script_id, "material_id": key, "usage_position": position,
             "seed_namespace": actor.seed_namespace}
            for key, position in new.items()
        ])
    audit(connection, actor, "script.materials", "script", script_id, ip_id=ip_id,
          before={"materials": old}, after={"materials": new})
    return True


def list_materials(connection, actor, ip_ids, ip_id, kind, query, filter_tags, ready_only, page, page_size, archived=False):
    item = db.material
    namespace = actor.seed_namespace
    filters = [item.c.seed_namespace == namespace, item.c.ip_id.in_([ip_id] if ip_id else ip_ids)]
    filters.append(item.c.archived_at.is_not(None) if archived else item.c.archived_at.is_(None))
    if kind:
        filters.append(item.c.kind == kind)
    if ready_only:
        filters.extend((item.c.processing_state == "ready", item.c.object_key.is_not(None)))
    tag_match = select(db.material_tag.c.material_id).where(db.material_tag.c.seed_namespace == namespace)
    if query:
        filters.append(or_(item.c.filename.contains(query, autoescape=True),
                           item.c.id.in_(tag_match.where(db.material_tag.c.label.contains(query, autoescape=True)))))
    for label in labels(filter_tags):
        filters.append(item.c.id.in_(tag_match.where(db.material_tag.c.label == label)))
    total = connection.scalar(select(func.count()).select_from(item).where(*filters))
    draft, frozen, version = db.script_material, db.version_material, db.version
    links = union(
        select(draft.c.material_id, draft.c.script_id).where(
            draft.c.seed_namespace == namespace,
        ),
        select(frozen.c.material_id, version.c.script_id).join(
            version, version.c.id == frozen.c.version_id,
        ).where(frozen.c.seed_namespace == namespace,
                version.c.seed_namespace == namespace),
    ).subquery()
    counts = (select(links.c.material_id, func.count().label("uses")).join(
        db.script, db.script.c.id == links.c.script_id,
    ).where(db.script.c.ip_id.in_(ip_ids), db.script.c.seed_namespace == namespace)
        .group_by(links.c.material_id).subquery())
    uses = func.coalesce(counts.c.uses, 0)
    rows = connection.execute(select(item, uses.label("uses")).outerjoin(
        counts, counts.c.material_id == item.c.id,
    ).where(*filters).order_by(uses.desc(), item.c.created_at.desc(), item.c.id)
        .offset((page - 1) * page_size).limit(page_size)).mappings().all()
    tags = tags_for(connection, actor, [row["id"] for row in rows])
    return {
        "total": total,
        "items": [{**describe(row), "tags": tags[row["id"]], "references": row["uses"]}
                  for row in rows],
    }


def references(connection, actor, material_id, ip_id):
    namespace = actor.seed_namespace
    script, version, draft, frozen = db.script, db.version, db.script_material, db.version_material
    common = (script.c.seed_namespace == namespace, script.c.ip_id == ip_id)
    draft_rows = connection.execute(select(
        script.c.id.label("script_id"), script.c.title, draft.c.usage_position,
    ).join(script, script.c.id == draft.c.script_id).where(
        *common, draft.c.seed_namespace == namespace, draft.c.material_id == material_id,
    ).order_by(script.c.title, script.c.id)).mappings()
    items = [{**row, "version_no": None} for row in draft_rows]
    frozen_rows = connection.execute(select(
        script.c.id.label("script_id"), version.c.title, frozen.c.usage_position, version.c.version_no,
    ).select_from(frozen.join(version, version.c.id == frozen.c.version_id).join(
        script, script.c.id == version.c.script_id,
    )).where(*common, frozen.c.seed_namespace == namespace, version.c.seed_namespace == namespace,
             frozen.c.material_id == material_id).order_by(script.c.title, script.c.id, version.c.version_no.desc())).mappings()
    return items + [dict(row) for row in frozen_rows]


def is_referenced(connection, actor, material_id):
    for table in (db.script_material, db.version_material):
        if connection.scalar(select(table.c.material_id).where(
            table.c.material_id == material_id, table.c.seed_namespace == actor.seed_namespace,
        ).limit(1).with_for_update()) is not None:
            return True
    return False
