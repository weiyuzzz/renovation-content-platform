from io import StringIO
import json

import pytest

from app.convert_drafts import batches, convert

HEAD = "来源,IP标准名,标题,主体内容,抖音文案,小红书备选标题,历史状态\n"
ROW = '001,演练 IP 1,标题,正文,"第一段\n第二段","甲\n乙",已发布\n'


def test_csv_preserves_keys_copy_and_splits_batches():
    rows, unused = convert(StringIO(HEAD + ROW), {"source_key": "来源"})
    assert unused == ["历史状态"]
    assert rows[0]["source_key"] == "001"
    assert rows[0]["content"]["platform_copy"]["douyin"] == "第一段\n第二段"
    assert rows[0]["content"]["alternative_titles"]["xiaohongshu"] == ["甲", "乙"]
    assert len(rows[0]["content"]) == 11
    documents = list(batches([{**rows[0], "source_key": str(i)} for i in range(201)], "space.table"))
    assert [len(json.loads(body)["records"]) for body in documents] == [200, 1]


@pytest.mark.parametrize("csv", [HEAD + ROW + ROW, HEAD + ROW.replace("001", " "), HEAD + "001,x,y\n", HEAD])
def test_invalid_rows_are_not_silently_removed(csv):
    with pytest.raises(ValueError):
        convert(StringIO(csv), {"source_key": "来源"})
