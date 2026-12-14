from datetime import UTC, datetime
from pathlib import Path
from re import fullmatch
from shutil import rmtree
from tempfile import TemporaryDirectory
from typing import Annotated
from urllib.parse import unquote
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import ValidationError
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from app.api.access import content_session
from app.contracts.material import Archive, BatchTags, Kind, Tag, Tags, Upload
from app.core import media_store
from app.persistence import tables as db
from app.services import materials, scripting
from app.services.common import DomainError, audit
from app.services.publication import lock_record

router = APIRouter(prefix="/materials", tags=["materials"])


def storage(request):
    directory = request.app.state.settings.media_path
    if directory is None:
        raise DomainError(503, "MEDIA_STORAGE_UNAVAILABLE", "请先配置私有素材存储。")
    return directory.resolve()


@router.get("")
def list_items(
    request: Request, ip_id: UUID | None = None, kind: Kind | None = None,
    q: Annotated[str, Query(max_length=120)] = "",
    tags: Annotated[list[Tag] | None, Query(max_length=12)] = None,
    ready: bool = False, archived: bool = False, page: Annotated[int, Query(ge=1, le=10000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 12,
):
    with content_session(request) as (connection, actor):
        ips = connection.execute(select(db.ip.c.id, db.ip.c.canonical_name).where(
            db.ip.c.seed_namespace == actor.seed_namespace, scripting.visibility(actor, db.ip.c.id),
        ).order_by(db.ip.c.canonical_name)).mappings().all()
        selected = str(ip_id) if ip_id else None
        if selected:
            scripting.require_access(actor, selected)
        data = materials.list_materials(connection, actor, [ip["id"] for ip in ips], selected, kind,
                                        q.strip(), tags or [], ready, page, page_size, archived)
        return {"ips": [dict(ip) for ip in ips], "multipart": request.app.state.object_store is not None, **data}


def authorize_upload(request, ip_id):
    with content_session(request) as (connection, actor):
        actor.require_operator()
        lock_record(connection, actor, db.ip, ip_id)


def store_uploaded(request, entry, mime, directory, stage, key, size):
    target = directory / key
    moved = False
    try:
        if not media_store.matches_signature(stage / "original", mime):
            raise DomainError(422, "INVALID_MEDIA", "文件内容与所选格式不符。")
        media_store.thumbnail(request.app.state.settings.ffmpeg_binary, stage / "original", stage / "thumbnail.jpg", mime)
        with content_session(request) as (connection, actor):
            actor.require_operator()
            ip_id = str(entry.ip_id)
            lock_record(connection, actor, db.ip, ip_id)
            filename = Path(entry.filename.replace("\\", "/")).name.strip()
            if not filename or any(ord(character) < 32 for character in filename):
                raise DomainError(422, "INVALID_FILENAME", "请使用有效的素材文件名。")
            connection.execute(db.material.insert().values(
                id=key, ip_id=ip_id, kind=entry.kind, filename=filename, mime=mime, bytes=size,
                provider="local", object_key=key, processing_state="ready", seed_namespace=actor.seed_namespace,
            ))
            _, tags = materials.save_labels(connection, actor, key, entry.tags)
            audit(connection, actor, "material.upload", "material", key, ip_id=ip_id,
                  after={"kind": entry.kind, "bytes": size, "tags": tags})
            stage.rename(target)
            moved = True
    except BaseException:
        if moved:
            rmtree(target)
        raise
    return {"id": key}


@router.post("", status_code=201)
async def upload(request: Request):
    try:
        entry = Upload.model_validate_json(unquote(request.headers.get("x-material-metadata", "")))
    except ValidationError as error:
        raise DomainError(422, "INVALID_METADATA", "请填写 IP、素材类型和有效标签。") from error
    ip_id = str(entry.ip_id)
    await run_in_threadpool(authorize_upload, request, ip_id)
    mime = request.headers.get("content-type", "")
    if mime not in media_store.FORMATS or (entry.kind == "video") != (mime == "video/mp4"):
        raise DomainError(415, "INVALID_MEDIA_TYPE", "视频支持 MP4，图片与封面支持 JPEG、PNG、WebP。")
    length = request.headers.get("content-length")
    if length and length.isdecimal() and int(length) > media_store.MAX_BYTES:
        raise DomainError(413, "MEDIA_TOO_LARGE", "单个素材不能超过 2 GB。")
    directory = storage(request)
    directory.mkdir(parents=True, exist_ok=True)
    key = str(uuid4())
    size = 0
    with TemporaryDirectory(prefix=".upload-", dir=directory) as temporary:
        stage = Path(temporary)
        with (stage / "original").open("wb") as output:
            async for chunk in request.stream():
                size += len(chunk)
                if size > media_store.MAX_BYTES:
                    raise DomainError(413, "MEDIA_TOO_LARGE", "单个素材不能超过 2 GB。")
                if chunk:
                    await run_in_threadpool(output.write, chunk)
        if not size:
            raise DomainError(422, "EMPTY_MEDIA", "请选择非空文件。")
        return await run_in_threadpool(store_uploaded, request, entry, mime, directory, stage, key, size)


@router.put("/{material_id}/tags")
def edit_tags(material_id: UUID, body: Tags, request: Request):
    with content_session(request) as (connection, actor):
        actor.require_operator()
        row = lock_record(connection, actor, db.material, str(material_id))
        if row["archived_at"]:
            raise DomainError(409, "MATERIAL_ARCHIVED", "已归档素材请恢复后重新打标。")
        old, new = materials.save_labels(connection, actor, row["id"], body.tags)
        if old != new:
            audit(connection, actor, "material.tags", "material", row["id"], ip_id=row["ip_id"],
                  before={"tags": old}, after={"tags": new})
        return {"tags": new}


def stream_object(request, material_id, thumbnail):
    s3 = request.app.state.object_store
    if s3 is None:
        raise DomainError(503, "OBJECT_STORE_UNAVAILABLE", "私有对象存储 尚未配置。")
    byte_range = request.headers.get("range") if not thumbnail else None
    if byte_range and not fullmatch(r"bytes=(?:[0-9]+-[0-9]*|-[0-9]+)", byte_range):
        raise DomainError(416, "INVALID_MEDIA_RANGE", "文件读取范围无效。")
    response = s3.read(material_id, thumbnail, byte_range)
    body = response["Body"]

    def chunks():
        try:
            yield from body.iter_chunks(256 * 1024)
        finally:
            body.close()

    headers = {
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Length": str(response["ContentLength"]), "Accept-Ranges": "bytes",
    }
    if "ContentRange" in response:
        headers["Content-Range"] = response["ContentRange"]
    return StreamingResponse(chunks(), media_type=response["ContentType"],
                             headers=headers, status_code=206 if "ContentRange" in response else 200)


@router.put("/tags/batch")
def bulk_tags(body: BatchTags, request: Request):
    ids = sorted({str(key) for key in body.material_ids})
    additions = materials.labels(body.tags)
    if not additions:
        raise DomainError(422, "EMPTY_TAGS", "请输入要追加的标签。")
    with content_session(request) as (connection, actor):
        actor.require_operator()
        rows = [lock_record(connection, actor, db.material, key) for key in ids]
        current = materials.tags_for(connection, actor, ids)
        changed = 0
        for row in rows:
            if row["archived_at"]:
                raise DomainError(409, "MATERIAL_ARCHIVED", "已归档素材请恢复后重新打标。")
            labels = sorted(set(current[row["id"]]) | set(additions))
            if len(labels) > 12:
                raise DomainError(422, "TOO_MANY_TAGS", "追加后每个素材最多保留 12 个标签。")
            old, new = materials.save_labels(connection, actor, row["id"], labels)
            if old != new:
                changed += 1
                audit(connection, actor, "material.bulk_tags", "material", row["id"], ip_id=row["ip_id"],
                      before={"tags": old}, after={"tags": new})
        return {"updated": changed}


@router.get("/{material_id}/references")
def references(material_id: UUID, request: Request):
    with content_session(request) as (connection, actor):
        item = connection.execute(select(db.material).where(
            db.material.c.id == str(material_id), db.material.c.seed_namespace == actor.seed_namespace,
        )).mappings().one_or_none()
        if item is None:
            raise DomainError(404, "NOT_FOUND", "找不到素材。")
        scripting.require_access(actor, item["ip_id"])
        return {"items": materials.references(connection, actor, item["id"], item["ip_id"])}


@router.put("/{material_id}/archive")
def archive(material_id: UUID, body: Archive, request: Request):
    with content_session(request) as (connection, actor):
        actor.require_operator()
        row = lock_record(connection, actor, db.material, str(material_id))
        if body.archived == bool(row["archived_at"]):
            return {"archived": body.archived}
        if body.archived and materials.is_referenced(connection, actor, row["id"]):
            raise DomainError(409, "MATERIAL_REFERENCED", "素材仍被脚本草稿或历史版本引用，不能归档。")
        archive_time = datetime.now(UTC).replace(tzinfo=None) if body.archived else None
        connection.execute(update(db.material).where(db.material.c.id == row["id"]).values(archived_at=archive_time))
        audit(connection, actor, "material.archive" if body.archived else "material.restore",
              "material", row["id"], ip_id=row["ip_id"], after={"archived": body.archived})
        return {"archived": body.archived}


@router.get("/{material_id}/{variant}")
def media(material_id: UUID, variant: str, request: Request):
    with content_session(request) as (connection, actor):
        row = connection.execute(select(db.material).where(
            db.material.c.id == str(material_id), db.material.c.seed_namespace == actor.seed_namespace,
        )).mappings().one_or_none()
        if not row or not materials.can_open(row) or variant not in ("file", "thumbnail"):
            raise DomainError(404, "NOT_FOUND", "素材文件不可用。")
        scripting.require_access(actor, row["ip_id"])
        mime = row["mime"]
        if row["provider"] == "minio" and row["object_key"] == row["id"]:
            remote_key = row["id"]
        else:
            remote_key = None
    if remote_key is not None:
        return stream_object(request, remote_key, variant == "thumbnail")
    if request.app.state.is_mock and row["provider"] == "fixture":
        from mocks.media_catalog import MEDIA_DIR, MEDIA_TYPES
        if row["object_key"] not in MEDIA_TYPES:
            raise DomainError(404, "NOT_FOUND", "素材文件不可用。")
        path = MEDIA_DIR / row["object_key"]
        if variant == "thumbnail" and row["kind"] == "video":
            path, mime = MEDIA_DIR / "mock-inspection-thumb.jpg", "image/jpeg"
    elif row["provider"] == "local" and row["object_key"] == row["id"]:
        path = storage(request) / row["id"] / ("original" if variant == "file" else "thumbnail.jpg")
        if variant == "thumbnail":
            mime = "image/jpeg"
    else:
        raise DomainError(404, "NOT_FOUND", "素材文件不可用。")
    if not path.is_file():
        raise DomainError(404, "NOT_FOUND", "素材文件不可用。")
    return FileResponse(path, media_type=mime, headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })
