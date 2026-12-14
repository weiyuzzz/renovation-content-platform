"""Offline reconciliation of draft CSV and historical evidence. Never grants approval."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from app.convert_drafts import convert


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_key: str = Field(min_length=1)
    version: int = Field(ge=1, strict=True)
    author: str = Field(min_length=1)
    status: Literal["draft", "submitted", "returned", "approved", "published"]
    reviewer: str | None = Field(None, min_length=1)
    reviewed_at: AwareDatetime | None = None
    video_key: str | None = Field(None, min_length=1)
    # Relative export path to SHA-256 for the version text and original attachments.
    files: dict[str, str] = Field(min_length=1)


def reconcile(records, rows, directory):
    root = directory.resolve(strict=True)
    versions = {row["source_key"]: set() for row in records}
    videos, hashes = set(), {}
    if not isinstance(rows, list):
        raise ValueError("历史清单应为数组。")
    for index, raw in enumerate(rows, 1):
        try:
            item = Evidence.model_validate(raw)
        except ValidationError:
            raise ValueError(f"历史清单第 {index} 项格式无效。") from None
        seen = versions.get(item.source_key)
        if seen is None or item.version in seen:
            raise ValueError(f"第 {index} 项无对应草稿或版本重复。")
        seen.add(item.version)
        reviewed = item.status in ("returned", "approved", "published")
        if reviewed != bool(item.reviewer) or reviewed != bool(item.reviewed_at):
            raise ValueError(f"第 {index} 项审核证据不完整或与状态不符。")
        if bool(item.video_key) != (item.status == "published") or item.video_key in videos:
            raise ValueError(f"第 {index} 项发布关联异常。")
        if item.video_key:
            videos.add(item.video_key)
        for path, digest in item.files.items():
            target = (root / path).resolve()
            if Path(path).is_absolute() or not target.is_relative_to(root) or not target.is_file():
                raise ValueError(f"第 {index} 项文件缺失或越界。")
            if target not in hashes:
                with target.open("rb") as stream:
                    hashes[target] = file_digest(stream, "sha256").hexdigest()
            if hashes[target] != digest:
                raise ValueError(f"第 {index} 项文件校验失败。")
    if any(not seen or min(seen) != 1 or max(seen) != len(seen) for seen in versions.values()):
        raise ValueError("有记录缺少历史清单或版本不连续。")
    return dict(records=len(records), versions=len(rows), videos=len(videos), files=len(hashes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("csv", "manifest", "directory"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--columns", type=Path)
    args = parser.parse_args()
    with args.csv.open(encoding="utf-8-sig", newline="") as stream:
        data, unused = convert(stream, json.loads(args.columns.read_text()) if args.columns else {})
    print(reconcile(data, json.loads(args.manifest.read_text(encoding="utf-8-sig")), args.directory))
    print("未写入数据库。仍需核对人员、状态和未映射列数", len(unused))
