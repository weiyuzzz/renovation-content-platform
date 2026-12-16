"""Extract verifiable sentence references without storing source text."""
import re
from unicodedata import normalize

from app.services.common import DomainError

VERSION = "transcript-v1"
RULES = {
    "conflict": ("冲突", [
        ("渗漏风险", r"渗水|漏水|渗漏|返潮"),
        ("预算风险", r"超支|超预算|增项|加价"),
        ("施工风险", r"返工|空鼓|开裂|踩坑|隐患|容易出错"),
        ("反差", r"但是|明明|却|反而|以为"),
    ]),
    "evidence": ("证据线索", [
        ("测量数据", r"\d+(?:\.\d+)?\s*(?:毫米|厘米|平方米|小时|分钟|公分|元|mm|cm|㎡|%)"),
        ("现场核验", r"实测|检查记录|验收单|实拍|对照|检测报告|前后对比"),
    ]),
    "action": ("行动建议", [
        ("引导互动", r"欢迎留言|评论区|点个赞|私信|关注我|记得收藏"),
        ("建议现场核对", r"(?:记得|务必|别忘了|建议|请|先去|一定要).{0,12}(?:检查|验收|核对|确认|拍照|保留|测量|留存)"),
    ]),
}


def analyze(text):
    if re.search(r"1[3-9](?:[\s-]*\d){9}", normalize("NFKC", text)):
        raise DomainError(422, "PRIVATE_TEXT", "疑似含手机号，请脱敏后重试。")
    sentences = [s.strip() for s in re.findall(r"[^。！？!?\r\n]+[。！？!?]*", text)
                 if any(c.isalnum() for c in s)]
    if not sentences:
        raise DomainError(422, "NO_TEXT", "请粘贴包含文字的文稿。")
    if max(map(len, sentences)) > 800:
        raise DomainError(422, "LONG_SENTENCE", "单句超过 800 字，请用换行或句末标点分段。")
    first = sentences[0]
    hook = "提问开场" if re.search(r"[？?]|为什么|如何|怎么|吗$", first) else "陈述开场"
    cards = [dict(key="opening", label="开场", tag=hook, number=1, quote=first)]
    for key, (label, patterns) in RULES.items():
        candidates = enumerate(sentences, 1)
        if key == "action":
            candidates = reversed(list(candidates))
        match = next(((i, s, tag) for i, s in candidates for tag, pattern in patterns
                      if re.search(pattern, s, re.I)), (None, None, None))
        number, quote, tag = match
        cards.append(dict(key=key, label=label, tag=tag, number=number, quote=quote))
    found = sorted((c for c in cards if c["number"]), key=lambda c: c["number"])
    structure = [f"第{c['number']}句 · {c['label']} · {c['tag']}" for c in found]
    conflict, evidence, action = cards[1:]
    focus = conflict["tag"] or "现场问题"
    proof = "用自己的现场记录核对" if evidence["tag"] else "补充可验证的现场依据"
    conclusion = f"围绕{focus}设计原创选题，{proof}，说明适用条件。"
    return dict(version=VERSION, count=len(sentences), cards=cards, fields=dict(
        hook_type=hook, structure=structure, tempo=f"共{len(sentences)}句，按原文顺序梳理，镜头节奏待核对",
        conversion_action=action["tag"] or "未识别到明确行动建议", conclusion=conclusion))
