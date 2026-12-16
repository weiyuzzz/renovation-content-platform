"""Offline guidance based on the exact compliance rule and saved revision."""
from copy import deepcopy
from unicodedata import normalize

from pydantic import ValidationError

from app.contracts.script import ScriptDraft
from app.persistence import tables as db
from app.services import scripting
from app.services.common import DomainError, audit
from app.services.publication import lock_record

GUIDANCE = {
    "absolute": ("绝对化用语", "缺少明确的比较范围和依据，容易让人误以为适用于所有情况。",
                 "说明本次方案的适用条件，用可以核对的现场细节代替排名。", "本次方案采用的"),
    "promise": ("功效承诺", "实际效果受施工条件、材料和使用方式影响，承诺可能超出可验证范围。",
                "核对合同与验收标准，说明适用条件和验证方式。", "以现场验收结果为准"),
    "competitor": ("贬低同行", "未经核实的同行评价可能造成误导。",
                   "去掉对他人的评价，改为介绍自己的施工步骤和检查方法。", "本次施工重点核对"),
}


def fold(value):
    return normalize("NFKC", value).casefold()


def spans(text, term):
    """Only offer edits on whole source characters that map exactly to a match."""
    needle = fold(term)
    pieces = [fold(char) for char in text]
    body = "".join(pieces)
    if not needle or fold(text) != body:
        return []
    edges = {0: 0}
    offset = 0
    for i, piece in enumerate(pieces, 1):
        offset += len(piece)
        edges[offset] = i
    found = []
    start = body.find(needle)
    while start >= 0:
        end = start + len(needle)
        if start in edges and end in edges:
            found.append((edges[start], edges[end]))
        start = body.find(needle, end)
    return found


def resolve(conn, actor, script_id, body):
    row = scripting.script_record(conn, actor, script_id, write=True)
    scripting.require_revision(row, body.expected_revision)
    if row["status"] not in scripting.EDITABLE:
        raise DomainError(409, "SCRIPT_LOCKED", "仅草稿和退回脚本可使用改写建议。")
    check = lock_record(conn, actor, db.compliance_check, str(body.check_id))
    if check["script_id"] != script_id or check["draft_revision"] != row["revision"]:
        raise DomainError(409, "STALE_CHECK", "检测与当前脚本不一致，请重新检测。")
    words, hits = scripting.rule_hits(conn, actor, row, check["scope"])
    if words["id"] != check["word_set_id"]:
        raise DomainError(409, "STALE_WORDS", "词库已更新，请重新检测。")
    if body.index >= len(hits) or body.index >= len(check["matches"]):
        raise DomainError(422, "UNKNOWN_HIT", "请选择有效命中项。")
    hit = hits[body.index]
    if any(hit[k] != check["matches"][body.index].get(k) for k in ("term", "field", "risk")):
        raise DomainError(409, "STALE_HIT", "命中项已变化，请重新检测。")
    content = dict(title=row["title"], **deepcopy(row["draft_content"]))
    target = content
    parts = hit["field"].split(".")
    for part in parts[:-1]:
        target = target[part]
    key = int(parts[-1]) - 1 if isinstance(target, list) else parts[-1]
    value = target[key]
    positions = spans(value, hit["term"])
    if not positions:
        raise DomainError(409, "MANUAL_EDIT", "字符规范化后无法准确定位，请手动修改并重新检测。")
    if body.occurrence >= len(positions):
        raise DomainError(422, "UNKNOWN_POSITION", "请选择有效位置。")
    start, end = positions[body.occurrence]
    name, reason, advice, example = GUIDANCE[hit["category"]]
    info = dict(**hit, category_name=name, reason=reason, advice=advice, example=example,
                word_version=words["version_no"], scope=check["scope"], count=len(positions),
                before=value[max(0, start-38):start], original=value[start:end], after=value[end:end+38])
    return row, info, content, target, key, start, end


def apply(conn, actor, script_id, body):
    if not body.confirmed:
        raise DomainError(422, "CONFIRM", "请先核对改写内容。")
    row, info, content, target, key, start, end = resolve(conn, actor, script_id, body)
    value = target[key]
    if fold(info["term"]) in fold(body.replacement):
        raise DomainError(422, "UNCHANGED_TERM", "替换内容仍包含该命中词，请修改。")
    target[key] = value[:start] + body.replacement + value[end:]
    try:
        draft = ScriptDraft(ip_id=row["ip_id"], title=content.pop("title"), content=content)
    except ValidationError:
        raise DomainError(422, "FIELD_LIMIT", "改写后超出字段限制，请缩短文字。") from None
    scripting.write_revision(conn, row, title=draft.title, draft_content=draft.content.model_dump(mode="json"))
    updated = scripting.script_record(conn, actor, script_id)
    scan = scripting.scan(conn, actor, updated, info["scope"])
    audit(conn, actor, "assistant.rewrite", "script", script_id, ip_id=row["ip_id"],
          after=dict(field=info["field"], category=info["category"], risk=info["risk"],
                     word_version=info["word_version"], scope=info["scope"], revision=updated["revision"],
                     outcome=scan["outcome"], remaining=len(scan["matches"])))
    return scripting.detail(conn, actor, script_id)
