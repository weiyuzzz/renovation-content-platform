"""Aggregate signed deals by the assigned account frozen at signing. No customer rows leave here."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Literal
from uuid import UUID, uuid4

from cryptography.fernet import InvalidToken
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import Field, StrictBool
from sqlalchemy import select

from app.persistence import tables as db
from app.services import campaigns, effective_spend, leads
from app.services.common import DomainError, audit, payload_hash


class Period(campaigns.Input):
    start: date
    end: date
    model: Literal["first", "last"]


class Confirmation(Period):
    confirmed: StrictBool
    ticket: str = Field(max_length=1024)


def totals():
    return dict(deals=0, amount=Decimal("0.00"))


def finish(row):
    return dict(deals=row["deals"], amount=str(row["amount"]), average=campaigns.ratio(row["amount"], row["deals"]))


def report(conn, actor, settings, period):
    campaigns.require(actor, "owner")
    start, end = period.start, period.end
    campaigns.check_range(start, end)
    if start.year < 1002:
        raise DomainError(422, "PERIOD", "无法计算上一周期，请重新选择日期。")
    prior = start - timedelta(days=(end - start).days + 1)
    vault = leads.Vault(settings, conn)
    lead = db.lead.c
    sales = select(lead.signed_on, lead.details).where(
        lead.seed_namespace == actor.seed_namespace, lead.signed_on.between(prior, end), lead.stage == "签约")
    current, previous, people = totals(), totals(), defaultdict(totals)
    for day, details in conn.execute(sales.execution_options(yield_per=250)):
        info = vault.open(details)
        amount = Decimal(info["amount"])
        buckets = [previous] if day < start else [current, people[info.get("signing_owner", "legacy")]]
        for group in buckets:
            group["amount"] += amount
            group["deals"] += 1
    u = db.user.c
    names = dict(conn.execute(select(u.id, u.display_name).where(
        u.id.in_([k for k in people if k and k != "legacy"]), u.seed_namespace == actor.seed_namespace)).all())
    names.update({None: "签约时未分配", "legacy": "历史归属待核对"})
    ranking = []
    for key, stats in sorted(people.items(), key=lambda kv: (-kv[1]["amount"], -kv[1]["deals"], kv[0] or "")):
        label = names.get(key, "历史账号")
        if key and key != "legacy":
            label += " · " + key[:8]
        ranking.append(dict(label=label, **finish(stats)))
    result = dict(**period.model_dump(mode="json"), current=finish(current), previous=finish(previous),
                  previous_start=prior.isoformat(), previous_end=(start - timedelta(days=1)).isoformat(),
                  people=ranking)
    if "owner" in actor.roles:
        stats = leads.attribution(conn, actor, start, end, period.model, "ip", all_groups=True)
        s = effective_spend.current(actor)
        forms = sum(conn.scalars(select(s.c.forms).where(s.c.day.between(start, end))))
        total = stats["total"]
        result.update(ips=stats["items"], total=dict(**total, forms=forms,
                      form_cost=campaigns.ratio(total["cost"], forms)), funnel=stats["funnel"])
    return result


def export(conn, actor, settings, body, *, preview):
    if "owner" not in actor.roles:
        raise DomainError(403, "OWNER_ONLY", "仅老板可导出经营报表。")
    data = report(conn, actor, settings, Period(**body.model_dump(include={"start", "end", "model"})))
    signature = payload_hash(dict(actor=actor.id, scope="business-v1", data=data)).encode()
    box = leads.Vault(settings, conn).box
    if preview:
        return dict(ticket=box.encrypt(uuid4().bytes + signature).decode(), people=len(data["people"]),
                    ips=len(data["ips"]), deals=data["current"]["deals"], amount=data["current"]["amount"])
    try:
        payload = box.decrypt(body.ticket.encode(), ttl=300)
    except InvalidToken:
        payload = b""
    if not body.confirmed or payload[16:] != signature:
        raise DomainError(409, "STALE_REPORT", "确认已失效或报表数据有变化，请重新预览。")
    event = str(UUID(bytes=payload[:16]))
    audit(conn, actor, "growth.export", "business_report", event, event_id=event,
          after={k: data[k] for k in ("start", "end", "model")})
    return workbook(data)


def workbook(data):
    book = Workbook()
    summary = book.active
    summary.title = "经营概览"
    summary.append(["统计开始", "统计结束", "归因", "消耗", "表单", "表单成本", "去重线索", "有效线索",
                    "有效线索成本", "签约单数", "真实获客成本", "签约金额", "平均签约额"])
    total = data["total"]
    summary.append([data["start"], data["end"], "首触" if data["model"] == "first" else "末触",
                    total["cost"], total["forms"], total["form_cost"], total["count"], total["valid"],
                    total["lead_cost"], data["current"]["deals"], total["acquisition_cost"],
                    data["current"]["amount"], data["current"]["average"]])
    summary.append([data["previous_start"], data["previous_end"], "上期签约对照", None, None, None, None, None,
                    None, data["previous"]["deals"], None, data["previous"]["amount"], data["previous"]["average"]])
    sales = book.create_sheet("签约业绩")
    sales.append(["签约时负责人（试算）", "签约单数", "签约金额", "平均签约额"])
    for r in data["people"]:
        sales.append([r["label"], r["deals"], r["amount"], r["average"]])
    ips = book.create_sheet("IP归因")
    ips.append(["IP", "消耗", "去重线索", "有效线索", "有效线索成本", "签约单数", "真实获客成本"])
    for r in data["ips"]:
        ips.append([r["label"], r["cost"], r["count"], r["valid"], r["lead_cost"], r["deals"], r["acquisition_cost"]])
    for sheet in book:
        sheet.freeze_panes = "A2"
        for i, cell in enumerate(sheet[1], 1):
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="30506B")
            sheet.column_dimensions[get_column_letter(i)].width = 36 if i == 1 else 20
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str):
                    # Preserve exact decimal strings and never interpret names as formulas.
                    cell.data_type = "s"
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()
