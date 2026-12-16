"""Offline response fixture. Only closed categories cross the adapter boundary."""
import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: Literal["防水", "瓷砖", "收纳", "工地"]
    tone: Literal["口语", "讲解"]


class RateLimited(Exception):
    """Adapter declined generation for quota reasons."""


class Generator(Protocol):
    def generate(self, brief: Brief) -> str: ...


class OfflineGenerator:
    def generate(self, brief: Brief) -> str:
        opening, middle, ending, stage = {
            "防水": ("防水做完了，贴砖之前还要看什么？",
                   "镜头从门口移到地漏、管根和墙角，请施工负责人逐处说明处理方式。再拍验收记录，遮住姓名和住址。",
                   "验收记录里，哪些部位已经核对过？开工前和负责人逐项确认。", "防水验收"),
            "瓷砖": ("同一块砖，为什么站远了看和贴近看不一样？",
                   "先拍整面墙的排版，再靠近拍转角、接缝和开孔。拿出排版图，逐一对照现场。",
                   "如果只能先确认一个细节，你会选对缝还是收边？", "瓦工"),
            "收纳": ("柜子装满了，常用的东西为什么还不好拿？",
                   "跟拍一次进门放包的动作，用纸胶带标出常用物品的位置，再演示拿取时是否需要弯腰或踮脚。",
                   "试着按每天使用的顺序，重新安排离门最近的那一格。", "柜体设计"),
            "工地": ("看工地时，怎么知道现场和图纸对得上？",
                   "用全景标出位置，再切到细节特写。把图纸和现场放在同一画面，请负责人说明差异和待核对项。",
                   "把今天没确认的地方列成清单，下次到场逐项复核。", None),
        }[brief.scene]
        if brief.tone == "讲解":
            opening = "今天从现场核对一个问题。" + opening
        return json.dumps(dict(
            content_provider=None, construction_phase=stage, main_content=opening + "\n" + middle + "\n" + ending,
            opening=opening, middle=middle, ending=ending,
            compliance_checklist=["核实现场与图纸一致性", "遮挡住址、姓名与联系方式"],
            platform_copy=dict(douyin=opening, xiaohongshu=middle, wechat_moments=ending),
            cover_title_reference=brief.scene + "现场核对清单",
            alternative_titles=dict(douyin=[opening], xiaohongshu=[brief.scene + "细节怎么查"], wechat_moments=[]),
            video_tag_references=["装修记录", brief.scene]), ensure_ascii=False)
