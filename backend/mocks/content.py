from app.contracts.script import ScriptContent


def example_script(number: int) -> ScriptContent:
    phase = ("水电", "泥瓦", "木作", "验收")[number % 4]
    return ScriptContent(
        content_provider=f"【测试】内容组 {number % 5 + 1}",
        construction_phase=phase,
        main_content=f"【测试脚本 {number:03d}】展示{phase}阶段常见检查点。",
        opening="今天到样板工地做现场检查。",
        middle=f"逐项演示{phase}阶段观察方法和检查顺序。",
        ending="保存本次检查清单，约定下次复查。",
        compliance_checklist=["人工核查测试文案"],
        platform_copy={
            "douyin": f"【测试】这是一段完整的{phase}阶段作品描述。",
            "xiaohongshu": None if number % 10 == 0 else "【测试】现场笔记。",
            "wechat_moments": "【测试】工地巡检记录。",
        },
        cover_title_reference=f"【测试】{phase}怎么检查",
        alternative_titles={
            "douyin": [f"{phase}检查流程"], "xiaohongshu": [], "wechat_moments": [],
        },
        video_tag_references=["测试数据", phase],
    )
