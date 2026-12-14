from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.access import content_session
from app.services import campaigns, leads, spend
from app.services.common import DomainError

router = APIRouter(prefix="/growth", tags=["Offline growth rehearsal"])


@router.get("/campaigns")
def report(request: Request, start: date, end: date):
    with content_session(request) as (conn, actor):
        return campaigns.report(conn, actor, start, end)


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
        return Response(spend.template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=spend.xlsx"})


@router.post("/spend/preflight")
async def preflight(request: Request):
    return await upload_sheet(request, preview=True)


@router.post("/spend")
async def upload(request: Request):
    return await upload_sheet(request, preview=False)


async def upload_sheet(request, *, preview):
    def authorize():
        with content_session(request) as (_, actor):
            campaigns.require(actor, "advertiser")

    await run_in_threadpool(authorize)
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > 1_000_000:
            raise DomainError(413, "TOO_LARGE", "工作簿不能超过 1 MB。")
        data.extend(part)

    def commit():
        sheet = spend.read_sheet(data)
        with content_session(request) as (conn, actor):
            return spend.process(conn, actor, sheet, data, preview=preview,
                                 expected=request.headers.get("X-Preview-Hash"))
    return await run_in_threadpool(commit)


@router.post("/leads/search")
def search(request: Request, body: leads.PhoneSearch, stage: leads.Stage | None = None, valid: bool | None = None):
    return listing(request, stage, 1, valid, body.phone)


@router.get("/leads")
def list_leads(request: Request, stage: leads.Stage | None = None, page: int = Query(1, ge=1, le=1000000),
               valid: bool | None = None):
    return listing(request, stage, page, valid)


def listing(request, stage, page, valid, phone=None):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.listing(conn, actor, leads.Vault(request.app.state.settings, conn), stage, page, phone, valid)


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


@router.get("/leads/{key}/history")
def history(request: Request, key: UUID, page: int = Query(1, ge=1, le=1000000)):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.history(conn, actor, leads.Vault(request.app.state.settings, conn), str(key), page)


@router.get("/attribution")
def attribution(request: Request, start: date, end: date, model: Literal["first", "last"],
                dimension: leads.Dimension = "video"):
    with content_session(request) as (conn, actor):
        return leads.attribution(conn, actor, start, end, model, dimension)


@router.post("/leads/{key}/phone")
def reveal_phone(request: Request, key: UUID):
    with content_session(request) as (conn, actor):
        campaigns.require(actor, "lead_staff")
        return leads.phone(conn, actor, str(key), leads.Vault(request.app.state.settings, conn))
