from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.access import content_session
from app.services import campaigns, lead_transfer, leads, performance, spend
from app.services.common import DomainError

router = APIRouter(prefix="/growth", tags=["Offline growth rehearsal"])


@router.get("/campaigns")
def report(request: Request, start: date, end: date,
           plan_page: int = Query(1, ge=1, le=1000000), video_page: int = Query(1, ge=1, le=1000000),
           plan_q: str = Query("", max_length=120), video_q: str = Query("", max_length=120),
           budget_pct: int = Query(100, ge=1, le=100), alerts_only: bool = False,
           pending: bool = False, form_limit: Decimal | None = Query(None, gt=0, max_digits=14, decimal_places=2)):
    with content_session(request) as (conn, actor):
        return campaigns.report(conn, actor, start, end, form_limit, video_page=video_page, plan_page=plan_page,
                                video_q=video_q.strip(), plan_q=plan_q.strip(), pending=pending,
                                budget_pct=budget_pct, alerts_only=alerts_only)


@router.post("/campaigns", status_code=201)
def campaign(request: Request, body: campaigns.Campaign):
    with content_session(request) as (conn, actor):
        return campaigns.create(conn, actor, body)


@router.put("/campaigns/{key}")
def edit_campaign(request: Request, key: UUID, body: campaigns.Edit):
    with content_session(request) as (conn, actor):
        return campaigns.edit(conn, actor, str(key), body)


@router.get("/spend")
def ledger(request: Request, start: date, end: date, page: int = Query(1, ge=1, le=1000000),
           campaign_id: UUID | None = None, batch_id: UUID | None = None, batches: bool = False):
    with content_session(request) as (conn, actor):
        return spend.ledger(conn, actor, start, end, page, campaign_id, batch_id, batches=batches)


@router.get("/template")
def template(request: Request):
    with content_session(request) as (_, actor):
        campaigns.require(actor, "advertiser")
        return workbook(spend.template(), "spend.xlsx")


@router.post("/spend/preflight")
async def preflight(request: Request):
    return await upload_sheet(request, preview=True)


@router.post("/spend")
async def upload(request: Request):
    return await upload_sheet(request, preview=False)


@router.get("/leads/template")
def lead_template(request: Request):
    with content_session(request) as (_, actor):
        campaigns.require(actor, "lead_staff")
        return workbook(lead_transfer.template(), "leads.xlsx")


def workbook(data, filename):
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={filename}", "Cache-Control": "no-store"})


@router.post("/leads/import/preflight")
async def preview_leads(request: Request):
    return await upload_sheet(request, preview=True, contacts=True)


@router.post("/leads/import")
async def import_leads(request: Request):
    return await upload_sheet(request, preview=False, contacts=True)


@router.post("/leads/export/preview")
def preview_export(request: Request, body: lead_transfer.Selection):
    with content_session(request) as (conn, actor):
        return lead_transfer.export(conn, actor, body, request.app.state.settings, preview=True)


@router.post("/leads/export")
def export_leads(request: Request, body: lead_transfer.Confirmation):
    with content_session(request) as (conn, actor):
        data = lead_transfer.export(conn, actor, body, request.app.state.settings, preview=False)
        return workbook(data, "masked-leads.xlsx")


async def upload_sheet(request, *, preview, contacts=False):
    def authorize():
        with content_session(request) as (_, actor):
            campaigns.require(actor, "lead_staff" if contacts else "advertiser")

    await run_in_threadpool(authorize)
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > 1_000_000:
            raise DomainError(413, "TOO_LARGE", "工作簿不能超过 1 MB。")
        data.extend(part)

    def commit():
        sheet = (lead_transfer if contacts else spend).read_sheet(data)
        with content_session(request) as (conn, actor):
            if contacts:
                return lead_transfer.process(conn, actor, sheet, data, preview=preview,
                                             expected=request.headers.get("X-Preview-Hash"),
                                             settings=request.app.state.settings)
            return spend.process(conn, actor, sheet, data, preview=preview,
                                 expected=request.headers.get("X-Preview-Hash"))
    return await run_in_threadpool(commit)


@router.post("/leads/search")
def search(request: Request, body: leads.PhoneSearch, stage: leads.Stage | None = None, valid: bool | None = None,
           compact: bool = False, reminder: leads.Reminder | None = None):
    return listing(request, stage, 1, valid, body.phone, compact=compact, reminder=reminder)


@router.get("/leads")
def list_leads(request: Request, stage: leads.Stage | None = None, page: int = Query(1, ge=1, le=1000000),
               valid: bool | None = None, compact: bool = False, reminder: leads.Reminder | None = None):
    return listing(request, stage, page, valid, compact=compact, reminder=reminder)


def listing(request, stage, page, valid, phone=None, *, compact, reminder):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.listing(conn, actor, leads.Vault(request.app.state.settings, conn), stage, page, phone, valid, compact=compact, reminder=reminder)


@router.post("/leads")
def capture(request: Request, body: leads.Contact):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.capture(conn, actor, body, leads.Vault(request.app.state.settings, conn))


@router.put("/leads/{key}")
def follow(request: Request, key: UUID, body: leads.Follow):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.follow(conn, actor, str(key), body, leads.Vault(request.app.state.settings, conn))


@router.put("/leads/{key}/assignment")
def assign(request: Request, key: UUID, body: leads.Assignment):
    with content_session(request) as (conn, actor):
        return leads.assign(conn, actor, str(key), body)


@router.get("/leads/{key}/touches")
def touches(request: Request, key: UUID, page: int = Query(1, ge=1, le=1000000)):
    with content_session(request) as (conn, actor):
        return leads.touches(conn, actor, str(key), page)


@router.get("/leads/{key}/history")
def history(request: Request, key: UUID, page: int = Query(1, ge=1, le=1000000)):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.history(conn, actor, leads.Vault(request.app.state.settings, conn), str(key), page)


@router.get("/attribution")
def attribution(request: Request, start: date, end: date, model: Literal["first", "last"],
                dimension: leads.Dimension = "video", page: int = Query(1, ge=1, le=1000000)):
    with content_session(request) as (conn, actor):
        return leads.attribution(conn, actor, start, end, model, dimension, page)


@router.post("/leads/{key}/phone")
def reveal_phone(request: Request, key: UUID):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.phone(conn, actor, str(key), leads.Vault(request.app.state.settings, conn))


@router.get("/scripts/{key}/deals")
def script_deals(request: Request, key: UUID, model: Literal["first", "last"],
                 page: int = Query(1, ge=1, le=1000000)):
    with content_session(request) as (conn, actor):
        return leads.script_deals(conn, actor, str(key), model, page)


@router.get("/spend/{key}/corrections")
def corrections(request: Request, key: UUID):
    with content_session(request) as (conn, actor):
        return spend.corrections(conn, actor, str(key))


@router.post("/spend/{key}/corrections")
def correct(request: Request, key: UUID, body: spend.Correction):
    with content_session(request) as (conn, actor):
        return spend.correct(conn, actor, str(key), body)


@router.get("/performance")
def overview(request: Request, start: date, end: date, model: Literal["first", "last"] = "first"):
    with content_session(request) as (conn, actor):
        return performance.report(conn, actor, request.app.state.settings,
                                  performance.Period(start=start, end=end, model=model))


@router.post("/performance/preview")
def preview_report(request: Request, body: performance.Period):
    with content_session(request) as (conn, actor):
        return performance.export(conn, actor, request.app.state.settings, body, preview=True)


@router.post("/performance/export")
def export_report(request: Request, body: performance.Confirmation):
    with content_session(request) as (conn, actor):
        return workbook(performance.export(conn, actor, request.app.state.settings, body, preview=False),
                        "business-report.xlsx")
