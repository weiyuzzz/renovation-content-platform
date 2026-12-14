from datetime import date
from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from app.api.access import content_session
from app.services import campaigns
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


@router.get("/template")
def template(request: Request):
    with content_session(request) as (_, actor):
        campaigns.require(actor, "advertiser")
        return Response(campaigns.template(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=spend.xlsx"})


@router.post("/spend")
async def upload(request: Request):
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
        entries = campaigns.read_sheet(data)
        with content_session(request) as (conn, actor):
            return campaigns.import_entries(conn, actor, entries)
    return await run_in_threadpool(commit)
