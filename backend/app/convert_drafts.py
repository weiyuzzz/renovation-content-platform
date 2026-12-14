"""Convert a UTF-8 CSV export locally without a database or network connection."""
import argparse
import csv
import json
from pathlib import Path
from re import fullmatch

from pydantic import ValidationError

from app.external.feishu import FeishuScript

FIELDS = {
    "source_key": "记录ID", "ip_key": "IP标准名", "title": "标题",
    "content_provider": "内容提供方", "construction_phase": "施工阶段", "main_content": "主体内容",
    "opening": "内容开头", "middle": "中段内容", "ending": "内容结尾",
    "compliance_checklist": "违禁词核查表", "cover_title_reference": "封面标题参考",
    "video_tag_references": "视频标签参考",
}
PLATFORMS = {"douyin": "抖音", "xiaohongshu": "小红书", "wechat_moments": "朋友圈"}
for key, name in PLATFORMS.items():
    FIELDS[f"platform_copy.{key}"] = name + "文案"
    FIELDS[f"alternative_titles.{key}"] = name + "备选标题"

REQUIRED = {"source_key", "ip_key", "title", "main_content"}


def convert(stream, overrides):
    if not isinstance(overrides, dict) or any(
        field not in FIELDS or not isinstance(value, str) or not value.strip() for field, value in overrides.items()
    ):
        raise ValueError("列映射应为标准字段到 CSV 表头的 JSON 对象。")
    fields = FIELDS | overrides
    reader = csv.DictReader(stream, strict=True)
    headers = reader.fieldnames or []
    if not headers or len(headers) != len(set(headers)) or len(fields) != len(set(fields.values())):
        raise ValueError("请检查表头是否为空或重复，以及是否有重复的列映射。")
    missing = {fields[key] for key in REQUIRED | overrides.keys()} - set(headers)
    if missing:
        raise ValueError("缺少列 " + "、".join(sorted(missing)))
    records, keys = [], set()
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"第 {reader.line_num} 行列数与表头不一致。")
        values = {key: row.get(column, "") for key, column in fields.items()}
        if not all(values[key].strip() for key in REQUIRED):
            raise ValueError(f"第 {reader.line_num} 行缺少来源键、IP、标题或主体内容。")
        if any(values[key].strip() != values[key] for key in ("source_key", "ip_key")):
            raise ValueError(f"第 {reader.line_num} 行来源键或 IP 首尾存在空格。")
        if values["source_key"] in keys:
            raise ValueError(f"第 {reader.line_num} 行来源键重复。")
        keys.add(values["source_key"])
        record = {key: values.pop(key) for key in ("source_key", "ip_key", "title")}
        titles, copy = {}, {}
        for platform in PLATFORMS:
            titles[platform] = values.pop(f"alternative_titles.{platform}").splitlines()
            copy[platform] = values.pop(f"platform_copy.{platform}") or None
        content = {key: value or None for key, value in values.items()}
        for key in ("compliance_checklist", "video_tag_references"):
            content[key] = values[key].splitlines()
        record["content"] = {**content, "platform_copy": copy, "alternative_titles": titles}
        try:
            records.append(FeishuScript.model_validate(record).model_dump(mode="json"))
        except ValidationError as exc:
            raise ValueError(f"第 {reader.line_num} 行格式或长度错误，请检查字段。") from exc
    if not records:
        raise ValueError("没有可转换的脚本。")
    return records, sorted(set(headers) - set(fields.values()))


def batches(records, table):
    if not fullmatch(r"[a-zA-Z0-9._:-]{1,128}", table):
        raise ValueError("表标识应为 1–128 位字母、数字、点、下划线、冒号或短横线。")
    header = json.dumps({"mapping_version": "draft-v1", "source_table": table})[:-1] + ', "records": ['
    parts, size = [], len(header) + 2
    for row in records:
        line = json.dumps(row, ensure_ascii=False)
        length = len(line.encode("utf-8")) + 2
        if length + len(header) + 2 > 3_000_000:
            raise ValueError("单行数据超过文件大小限制。")
        if len(parts) == 200 or size + length > 3_000_000:
            yield header + ",\n".join(parts) + "]}"
            parts, size = [], len(header) + 2
        parts.append(line)
        size += length
    if parts:
        yield header + ",\n".join(parts) + "]}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--table", required=True)
    parser.add_argument("--columns", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        mapping = json.loads(args.columns.read_text(encoding="utf-8-sig")) if args.columns else {}
        with args.csv.open(encoding="utf-8-sig", newline="") as stream:
            records, unused = convert(stream, mapping)
        files = list(batches(records, args.table))
        args.output.mkdir(parents=True, exist_ok=False)
        for index, body in enumerate(files, start=1):
            (args.output / f"draft-{index:04d}.json").write_bytes(body.encode("utf-8"))
    except (ValueError, csv.Error, OSError) as error:
        parser.exit(2, f"转换失败。{error}\n")
    print(f"已转换 {len(records)} 条草稿，输出 {len(files)} 个批次。请逐批预检。")
    if unused:
        print("未导入的列 " + "、".join(unused))


if __name__ == "__main__":
    main()
