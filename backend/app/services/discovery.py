"""Offline editorial suggestions. Never expose raw script bodies or profile text."""
from collections import Counter, defaultdict
from datetime import datetime, time
import re
from unicodedata import normalize

from sqlalchemy import select

from app.persistence import tables as db
from app.services.analytics import BEIJING, DAY
from app.services.common import DomainError, utc_naive
from app.services.dashboard_metrics import trial_metrics
from app.services.transcript import RULES

VERSION = "discovery-v1"
SCENES = {
    "防水": ("地漏和管根怎么验收", "贴砖前的复查清单"),
    "瓷砖": ("转角收边怎么看", "排版图与现场对照清单"),
    "收纳": ("玄关物品怎么放才顺手", "常用物品拿取动线实测"),
    "工地": ("图纸和现场怎么核对", "从全景到细节的复查清单"),
}


def structure(content):
    opening = (content.get("opening") or "").strip()
    tags = [("提问开场" if re.search(r"[？?]|为什么|如何|怎么", opening) else "陈述开场")
            if opening else "缺开场"]
    for field, key in (("middle", "evidence"), ("ending", "action")):
        text = (content.get(field) or "").strip()
        label, patterns = RULES[key]
        tags.append(next((tag for tag, regex in patterns if re.search(regex, text, re.I)),
                         ("未识别" if text else "缺少") + label))
    return " → ".join(tags)


def observations(conn, actor, ip, end, rules):
    now = datetime.now(BEIJING)
    if end.year < 2000 or end > now.date():
        raise DomainError(422, "INVALID_DATE", "请选择从 2000 年至今天的截止日期。")
    start = end - 29 * DAY
    result = trial_metrics(conn, actor, start, end, utc_naive(datetime.combine(start, time.min, BEIJING)),
                           utc_naive(datetime.combine(end + DAY, time.min, BEIJING)), [ip], utc_naive(now), rules)
    rows = result["ips"][0]["videos"]
    hits = [r["plan_id"] for r in rows if r["is_breakout"]]
    patterns = Counter()
    by_plan = {}
    if hits:
        plan, version, script = db.plan, db.version, db.script
        query = select(plan.c.id, version.c.content).select_from(
            plan.join(version, version.c.id == plan.c.version_id).join(script, script.c.id == version.c.script_id)
        ).where(plan.c.id.in_(hits), plan.c.ip_id == ip["id"], script.c.ip_id == ip["id"],
                *(t.c.seed_namespace == actor.seed_namespace for t in (plan, version, script)))
        for key, content in conn.execute(query):
            by_plan[key] = structure(content)
            patterns[by_plan[key]] += 1
    for row in rows:
        row["title"] = result["details"][row["plan_id"]]["title"]
        row["pattern"] = by_plan.get(row["plan_id"])
        gaps = []
        if row["views"] is None:
            gaps.append("缺有效七日播放")
        if row["baseline_samples"] < rules.breakout_min_samples:
            gaps.append(f"基线还差 {rules.breakout_min_samples - row['baseline_samples']} 条")
        elif row["baseline_median"] == "0":
            gaps.append("基线中位数为零")
        row["gaps"] = gaps
    return dict(start=start, end=end, minimum=rules.breakout_min_samples, multiplier=rules.breakout_multiplier,
                videos=rows[::-1], hits=len(hits), patterns=sorted(patterns.items(), key=lambda p: (-p[1], p[0])))


def normalized(value):
    return "".join(c for c in normalize("NFKC", value).casefold() if c.isalnum())


def candidates(conn, actor, ip, report):
    analysis, topic = db.analysis, db.topic
    sources = conn.execute(select(analysis).where(
        analysis.c.target_ip_id == ip["id"], analysis.c.seed_namespace == actor.seed_namespace
    ).order_by(analysis.c.created_at.desc(), analysis.c.id).limit(50)).mappings().all()
    seen = set()
    linked = defaultdict(list)
    for key, title, status in conn.execute(select(topic.c.analysis_id, topic.c.title, topic.c.status).where(
            topic.c.target_ip_id == ip["id"], topic.c.seed_namespace == actor.seed_namespace).with_for_update()):
        seen.add(normalized(title))
        if status != "discarded":
            linked[key].append(title)

    preferred = " ".join([*ip["must_topics"], ip["positioning"], ip["audience"]])
    avoid = [normalized(word) for word in ip["avoid_topics"] if normalized(word)]
    informal = "口语" in ip["voice"]
    transferable = next((pattern for pattern, count in report["patterns"]
                         if "缺" not in pattern and "未识别" not in pattern), None)
    ideas = []
    for source in sources:
        text = " ".join([source["conclusion"], source["hook_type"], *source["structure"], *linked[source["id"]]])
        if "渗漏风险" in text:
            text += " 防水"
        scenes = [s for s in SCENES if s != "工地" and (s in preferred or s in text)] or ["工地"]
        for scene in sorted(scenes, key=lambda s: s not in preferred):
            reason = "人设关键词" if scene in preferred else "拆解或关联选题" if scene in text else "通用场景"
            question = "问" in source["hook_type"]
            for index in ([0, 1] if question or informal else [1, 0]):
                title = scene + "｜" + SCENES[scene][index] + ("？" if index == 0 else "")
                style = "口语" if informal else "讲解"
                description = f"{style}风格，参考{len(source['structure'])}段拆解，用自己的现场记录复核。"
                if transferable:
                    description += "可试用命中样本结构：" + transferable + "。"
                key = normalized(title)
                if key in seen or any(word in normalized(title + description) for word in avoid):
                    continue
                seen.add(key)
                ideas.append(dict(title=title, description=description, analysis_id=source["id"],
                                  video_id=source["video_id"], reason=f"{reason} · {scene} · " +
                                  ("提问钩子" if question else "常规钩子")))
                if len(ideas) == 3:
                    return ideas, True
    return ideas, bool(sources)
