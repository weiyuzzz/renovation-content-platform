from app.external.feishu import FeishuScript
from mocks.content import example_script


class MockFeishuScriptReader:
    def read_scripts(self) -> list[FeishuScript]:
        return [
            FeishuScript(
                source_key=f"mock-feishu-row-{number:03d}",
                ip_key=f"mock-ip-{number:02d}",
                title=f"【MOCK 飞书】脚本 {number:03d}",
                content=example_script(number * 10),
            )
            for number in range(1, 6)
        ]
