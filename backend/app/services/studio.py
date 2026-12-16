"""Versioned prompt components. Raw IP and topic text never enter the provider payload."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.persistence import tables as db
from app.services.common import DomainError, add, audit
from app.services.discovery import normalized


class Template(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model: Literal["local", "gpt-4.1-mini", "gpt-4.1"] = "local"
    timeout: int = Field(default=3, ge=1, le=8)
    opening: Literal["跟随人设", "问题切入", "先看结果"] = "跟随人设"
    focus: Literal["跟随人设", "验收细节", "空间动线", "预算核对"] = "跟随人设"
    ending: Literal["现场核对", "收藏清单", "留言互动"] = "现场核对"


class Publish(Template):
    revision: int = Field(ge=0)


def history(conn, actor, ip_id, limit=10):
    t = db.studio
    return [dict(r) for r in conn.execute(select(t.c.revision, t.c.settings).where(
        t.c.ip_id == ip_id, t.c.seed_namespace == actor.seed_namespace
    ).order_by(t.c.revision.desc()).limit(limit)).mappings()]


def current(conn, actor, ip_id):
    return next(iter(history(conn, actor, ip_id, 1)), dict(revision=0, settings=Template().model_dump()))


def publish(conn, actor, ip_id, body):
    if current(conn, actor, ip_id)["revision"] != body.revision:
        raise DomainError(409, "STALE_TEMPLATE", "提示词版本已变化，请刷新后再保存。")
    revision = body.revision + 1
    key = add(conn, db.studio, actor, ip_id=ip_id, actor_id=actor.id, revision=revision,
              settings=body.model_dump(exclude={"revision"}))
    audit(conn, actor, "studio.publish", "studio_revision", key, ip_id=ip_id,
          after=dict(revision=revision, model=body.model))
    return dict(revision=revision)


def direction(ip, settings):
    text = " ".join([ip["positioning"], ip["audience"], *ip["must_topics"]])
    audience = ("首次装修" if re.search("首次|首装|新手", text) else
                "亲子家庭" if re.search("亲子|孩子|儿童", text) else
                "旧房改造" if re.search("老房|旧房|翻新", text) else "装修业主")
    focus = settings["focus"]
    if focus == "跟随人设":
        focus = ("预算核对" if re.search("预算|造价|省钱", text) else
                 "空间动线" if re.search("动线|收纳|小户型", text) else "验收细节")
    return dict(audience=audience, focus=focus, opening=settings["opening"], ending=settings["ending"])


def prompt(plan):
    return f"面向{plan['audience']}，开场采用{plan['opening']}，重点讲{plan['focus']}，结尾引导{plan['ending']}。"


def personalize(content, plan):
    fields = content.model_dump()
    hook = fields["opening"] or ""
    if plan["opening"] == "先看结果":
        hook = "先给你看现场，再对照原来的方案。"
    elif plan["opening"] == "问题切入":
        hook = "到现场最该先问什么？" + hook
    lead = {"首次装修": "第一次装修，先别急着签字。", "亲子家庭": "把镜头降到孩子的视线高度。",
            "旧房改造": "先拍下改造前的原貌。", "装修业主": ""}[plan["audience"]]
    middle = (fields["middle"] or fields["main_content"] or "") + {
        "预算核对": "对着报价单核对材料、用量和增项，遮住客户信息。",
        "空间动线": "沿日常行走路线拍一遍，标出需要绕行的位置。",
        "验收细节": "把核对结果逐项写进验收清单。"}[plan["focus"]]
    ending = {"现场核对": fields["ending"], "收藏清单": "收藏这份清单，下次到场逐项检查。",
              "留言互动": "你家还有哪处拿不准？欢迎留言。"}[plan["ending"]]
    fields.update(opening=lead + hook, middle=middle, ending=ending,
                  main_content="\n".join([lead + hook, middle, ending or ""]))
    fields["platform_copy"].update(douyin=lead + hook, xiaohongshu=middle, wechat_moments=ending)
    fields["alternative_titles"]["douyin"] = [lead + hook]
    return type(content).model_validate(fields, strict=True)


def quality(content, topic, outcome):
    segments = [normalized(value or "") for value in (
        content.main_content, content.opening, content.middle, content.ending,
        content.cover_title_reference, *content.platform_copy.model_dump().values(),
        *content.video_tag_references,
        *(title for titles in content.alternative_titles.model_dump().values() for title in titles)
    )]
    absent = [label for field, label in (("opening", "开场"), ("middle", "中段"), ("ending", "结尾"))
              if not (getattr(content, field) or "").strip()]

    def hits(key):
        return sum(1 for word in map(normalized, topic[key]) if word and any(word in s for s in segments))

    required = sum(bool(normalized(w)) for w in topic["must_topics"])
    forbidden = hits("avoid_topics")
    middle = content.middle or ""
    evidence = re.search(r"核对|实测|记录|图纸|排版图|清单|对照|标出|演示", middle)
    checks = [
        ("段落", not absent, "缺少" + "、".join(absent) if absent else "开场、中段和结尾齐全"),
        ("现场依据", bool(evidence), "中段含“" + evidence.group() + "”" if evidence else "中段缺少核验线索"),
        ("禁谈词", not forbidden, f"命中 {forbidden} 项"),
        ("词库", outcome == "clear", "未命中" if outcome == "clear" else "请复核检测明细"),
    ]
    if required:
        found = hits("must_topics")
        checks.append(("必谈词", found == required, f"覆盖 {found}/{required} 项"))
    return dict(passed=sum(row[1] for row in checks), items=[
        dict(label=label, passed=ok, detail=detail) for label, ok, detail in checks])
