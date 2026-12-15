"""Bounded single-sheet templates shared by offline imports."""
from datetime import date, datetime
from io import BytesIO
import re
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from pydantic import ValidationError

from app.services.common import DomainError


def template(columns):
    book = Workbook()
    book.active.append(columns)
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def read_sheet(raw, columns, model, limit):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            if len(archive.infolist()) > 100 or sum(i.file_size for i in archive.infolist()) > 8_000_000:
                raise ValueError()
        book = load_workbook(BytesIO(raw), read_only=True, keep_links=False)
        try:
            if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
                raise ValueError()
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            rows = sheet.iter_rows()
            if tuple(cell.value for cell in next(rows)) != columns:
                raise ValueError()
            entries, errors = {}, {}
            for index, row in enumerate(rows, 2):
                if index > limit + 1:
                    raise ValueError()
                if len(row) != len(columns):
                    errors[index] = "请按模板填写全部列"
                    continue
                invalid = [columns[i] for i, cell in enumerate(row)
                           if cell.data_type in ("f", "e", "b") or isinstance(cell.value, bool)]
                if invalid:
                    errors[index] = "、".join(invalid) + "不能使用公式、错误值或布尔值"
                    continue
                fields = dict(zip(model.model_fields, (cell.value for cell in row), strict=True))
                day = fields["day"]
                if isinstance(day, datetime):
                    fields["day"] = day.date()
                elif not isinstance(day, date) and not (
                    isinstance(day, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)
                ):
                    errors[index] = "日期应为 YYYY-MM-DD"
                    continue
                try:
                    entries[index] = model.model_validate(fields)
                except ValidationError as exc:
                    names = dict(zip(model.model_fields, columns, strict=True))
                    errors[index] = "、".join(names[e["loc"][0]] for e in exc.errors()) + "格式或范围不符"
            if not entries and not errors:
                raise ValueError()
            return entries, errors
        finally:
            book.close()
    except Exception as error:
        raise DomainError(422, "INVALID_XLSX", f"请使用单页原始表头，填写 1 至 {limit} 行。") from error
