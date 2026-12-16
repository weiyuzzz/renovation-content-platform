from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.api.access import content_session
from app.persistence import tables as db
from app.services import scripting, transcript
from app.services.common import DomainError, audit
from app.services.publication import lock_record

router = APIRouter(prefix="/benchmark/videos", tags=["Offline transcript analysis"])


class Transcript(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_ip_id: UUID
    authorized: StrictBool
    text: str = Field(min_length=1, max_length=12000)


@router.post("/{video_id}/transcript")
def preview(video_id: UUID, body: Transcript, request: Request):
    with content_session(request) as (conn, actor):
        ip_id = str(body.target_ip_id)
        scripting.require_access(actor, ip_id, write=True)
        lock_record(conn, actor, db.ip, ip_id)
        lock_record(conn, actor, db.benchmark_video, str(video_id))
        if not body.authorized:
            raise DomainError(422, "RIGHTS", "请先确认文稿使用权。")
        result = transcript.analyze(body.text)
        audit(conn, actor, "assistant.transcript", "benchmark_video", str(video_id), ip_id=ip_id,
              after=dict(version=result["version"], sentences=result["count"]))
        return result
