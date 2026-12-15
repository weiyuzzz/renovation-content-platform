"""Small, bounded personal exports. Keep platform credentials out of submitted files."""
import csv
from datetime import datetime
from io import BytesIO, StringIO
from zipfile import ZipFile

from openpyxl import load_workbook

from app.convert_drafts import FIELDS, convert
from app.services.common import DomainError

VIDEO_COLUMNS = ("抖音号", "作品ID", "采集时间", "播放量", "点赞数", "评论数")
LIMIT = 100


def template(provider):
    columns = FIELDS.values() if provider == "feishu" else VIDEO_COLUMNS
    stream = StringIO()
    csv.writer(stream).writerow(columns)
    return stream.getvalue().encode("utf-8-sig")


def excel(raw):
    with ZipFile(BytesIO(raw)) as archive:
        if len(archive.infolist()) > 100 or sum(f.file_size for f in archive.infolist()) > 8_000_000:
            raise ValueError()
    book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
    try:
        if len(book.sheetnames) != 1:
            raise ValueError()
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        for number, cells in enumerate(sheet.iter_rows(), 1):
            if number > LIMIT + 1 or len(cells) > 80:
                raise ValueError()
            row = []
            for cell in cells:
                if cell.data_type in ("f", "e", "b"):
                    raise DomainError(422, "CELL", f"第 {number} 行含公式、错误或布尔值，请先转为文本。")
                value = cell.value
                row.append(value.isoformat() if isinstance(value, datetime) else value)
            yield row
    finally:
        book.close()


def parse(raw, provider):
    try:
        if raw.startswith(b"PK"):
            lines = excel(raw)
        else:
            lines = csv.reader(StringIO(raw.decode("utf-8-sig")), strict=True)
        headers = [str(v or "").strip() for v in next(lines)]
        if not all(headers) or len(headers) != len(set(headers)) or not 1 <= len(headers) <= 80:
            raise ValueError()
        required = {"记录ID", "IP标准名", "标题", "主体内容"} if provider == "feishu" else set(VIDEO_COLUMNS[:4])
        if not required.issubset(headers):
            raise DomainError(422, "COLUMNS", "缺少列 " + "、".join(sorted(required - set(headers))))
        rows = []
        for i, values in enumerate(lines, 2):
            if i > LIMIT + 1 or len(values) > len(headers):
                raise ValueError()
            row = dict(zip(headers, values))
            if any(row.get(k) is not None and not isinstance(row[k], str) for k in ("作品ID", "抖音号", "记录ID")):
                raise DomainError(422, "ID_AS_NUMBER", f"第 {i} 行的编号或抖音号必须使用文本格式，避免丢失精度。")
            columns = FIELDS.values() if provider == "feishu" else VIDEO_COLUMNS
            rows.append({key: row[key] for key in columns if key in row})
        return rows
    except DomainError:
        raise
    except Exception as exc:
        raise DomainError(422, "BAD_FILE", "请用单页 XLSX 或 UTF-8 CSV，表头唯一，最多 100 行。") from exc


def drafts(rows):
    stream = StringIO()
    writer = csv.DictWriter(stream, fieldnames=FIELDS.values(), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    stream.seek(0)
    try:
        return convert(stream, {})[0]
    except ValueError as exc:
        if str(exc).startswith("第 "):
            raise DomainError(422, "DRAFT_FORMAT", str(exc)) from None
        raise DomainError(422, "DRAFT_FORMAT", "请核对脚本必填列与格式。") from None
    except csv.Error:
        raise DomainError(422, "DRAFT_FORMAT", "请核对记录ID是否唯一、必填字段、文本长度与 IP 标准名。") from None
