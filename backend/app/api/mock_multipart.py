from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from app.api.mock_content import content_session
from app.contracts.multipart import MultipartUpload, PART_BYTES
from app.core import media_store
from app.persistence import tables as db
from app.services import materials
from app.services.common import DomainError, add, audit
from app.services.publication import lock_record

router = APIRouter(prefix="/mock/workspace/material-uploads", tags=["Mock multipart uploads"])
TTL = timedelta(hours=24)


def store(request):
    result = request.app.state.object_store
    if result is None:
        raise DomainError(503, "OBJECT_STORE_UNAVAILABLE", "开发 MinIO 尚未配置。")
    return result


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def task(connection, actor, upload_key):
    actor.require_operator()
    row = lock_record(connection, actor, db.material_upload, str(upload_key))
    if row["actor_id"] != actor.id:
        raise DomainError(404, "NOT_FOUND", "没有可访问的上传任务。")
    if row["expires_at"] <= now() and row["status"] == "open":
        raise DomainError(409, "UPLOAD_EXPIRED", "上传任务已过期，请重新选择文件。")
    return row


def update_task(connection, row, **values):
    connection.execute(update(db.material_upload).where(db.material_upload.c.id == row["id"]).values(**values))


def descriptor(s3, row):
    parts = []
    assembled = row["status"] == "ready" or s3.exists(row["id"])
    if not assembled:
        parts = [entry["PartNumber"] for entry in s3.parts(row["id"], row["multipart_id"])]
    if assembled:
        parts = list(range(1, len(row["hashes"]) + 1))
    return {"id": row["id"], "part_size": PART_BYTES, "received": parts, "status": row["status"]}


@router.post("")
def begin(body: MultipartUpload, request: Request):
    if body.mime not in media_store.FORMATS or (body.kind == "video") != (body.mime == "video/mp4"):
        raise DomainError(415, "INVALID_MEDIA_TYPE", "视频支持 MP4，图片与封面支持 JPEG、PNG、WebP。")
    if len(body.hashes) != (body.size + PART_BYTES - 1) // PART_BYTES:
        raise DomainError(422, "INVALID_PARTS", "分片清单与文件大小不符。")
    filename = Path(body.filename.replace("\\", "/")).name.strip()
    if not filename or any(ord(character) < 32 for character in filename):
        raise DomainError(422, "INVALID_FILENAME", "请使用有效的素材文件名。")
    labels = materials.labels(body.tags)
    identity = sha256(
        f"{body.size}|{body.mime}|{filename}|{'|'.join(body.hashes)}".encode()
    ).hexdigest()
    ip_id = str(body.ip_id)
    with content_session(request) as (connection, actor):
        actor.require_operator()
        s3 = store(request)
        lock_record(connection, actor, db.ip, ip_id)
        table = db.material_upload
        row = connection.execute(select(table).where(
            table.c.actor_id == actor.id, table.c.ip_id == ip_id, table.c.kind == body.kind,
            table.c.fingerprint == identity, table.c.seed_namespace == actor.seed_namespace,
        ).with_for_update()).mappings().one_or_none()
        if row:
            if row["status"] == "invalid":
                raise DomainError(422, "INVALID_MEDIA", "该文件无法解码，请更换文件后重试。")
            if row["status"] == "ready":
                asset = lock_record(connection, actor, db.material, row["id"])
                if asset["archived_at"] is not None:
                    raise DomainError(409, "MATERIAL_ARCHIVED", "同一文件已经归档，请从已归档素材中恢复。")
                return descriptor(s3, row)
            changes = {"tags": labels, "expires_at": now() + TTL}
            if row["expires_at"] <= now() and not s3.exists(row["id"]):
                s3.abort(row["id"], row["multipart_id"])
                changes["multipart_id"] = s3.begin(row["id"], body.mime)
            update_task(connection, row, **changes)
            return descriptor(s3, {**row, **changes})
        key = add(connection, table, actor, actor_id=actor.id, ip_id=ip_id, kind=body.kind, fingerprint=identity,
                  filename=filename, mime=body.mime, size=body.size, hashes=body.hashes, tags=labels,
                  multipart_id="", status="open", expires_at=now() + TTL)
        upload_id = s3.begin(key, body.mime)
        connection.execute(update(table).where(table.c.id == key).values(multipart_id=upload_id))
        return {"id": key, "part_size": PART_BYTES, "received": [], "status": "open"}


@router.get("/{upload_key}")
def upload_status(upload_key: UUID, request: Request):
    with content_session(request) as (connection, actor):
        return descriptor(store(request), task(connection, actor, upload_key))


def expected_length(row, part):
    if row["status"] != "open" or not 1 <= part <= len(row["hashes"]):
        raise DomainError(409, "PART_NOT_ALLOWED", "分片编号无效或上传已结束。")
    return min(PART_BYTES, row["size"] - (part - 1) * PART_BYTES)


def part_size(request, upload_key, part):
    with content_session(request) as (connection, actor):
        return expected_length(task(connection, actor, upload_key), part)


def save_part(request, upload_key, part, body):
    s3 = store(request)
    with content_session(request) as (connection, actor):
        row = task(connection, actor, upload_key)
        if len(body) != expected_length(row, part) or sha256(body).hexdigest() != row["hashes"][part - 1]:
            raise DomainError(422, "PART_HASH_MISMATCH", "分片与原文件不匹配，请重新选择同一个文件。")
        if s3.exists(row["id"]):
            raise DomainError(409, "UPLOAD_ASSEMBLED", "文件已合并，请继续完成上传。")
        s3.put_part(row["id"], row["multipart_id"], part, body)


@router.put("/{upload_key}/parts/{part}", status_code=204)
async def upload_part(upload_key: UUID, part: int, request: Request):
    size = await run_in_threadpool(part_size, request, upload_key, part)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > size:
            raise DomainError(413, "PART_TOO_LARGE", "分片超出声明大小。")
        data.extend(chunk)
    await run_in_threadpool(save_part, request, upload_key, part, bytes(data))


def prepare_thumbnail(s3, row, settings):
    if s3.exists(row["id"], thumbnail=True):
        return
    with TemporaryDirectory(prefix=f"material-{settings.environment}-finalize-", dir=settings.mock_media_path) as temporary:
        source, target = Path(temporary) / "original", Path(temporary) / "thumbnail.jpg"
        body = s3.read(row["id"])["Body"]
        try:
            with source.open("wb") as output:
                copyfileobj(body, output, 1024**2)
        finally:
            body.close()
        if not media_store.matches_signature(source, row["mime"]):
            raise DomainError(422, "INVALID_MEDIA", "文件内容与所选格式不符。")
        media_store.thumbnail(settings.ffmpeg_binary, source, target, row["mime"])
        s3.put_thumbnail(row["id"], target)


@router.post("/{upload_key}/complete")
def complete(upload_key: UUID, request: Request):
    s3 = store(request)
    invalid = None
    with content_session(request) as (connection, actor):
        row = task(connection, actor, upload_key)
        key = row["id"]
        if row["status"] == "ready":
            return {"id": key}
        if row["status"] == "invalid":
            raise DomainError(422, "INVALID_MEDIA", "该文件无法解码，请更换文件后重试。")
        if not s3.exists(key):
            parts = s3.parts(key, row["multipart_id"])
            if [part["PartNumber"] for part in parts] != list(range(1, len(row["hashes"]) + 1)):
                raise DomainError(409, "MISSING_PARTS", "还有分片未上传。")
            if any(part["Size"] != expected_length(row, part["PartNumber"]) for part in parts):
                raise DomainError(409, "INVALID_PARTS", "分片长度不正确。")
            s3.finish(key, row["multipart_id"], parts)
        settings = request.app.state.settings
        if settings.mock_media_path:
            settings.mock_media_path.mkdir(parents=True, exist_ok=True)
        try:
            prepare_thumbnail(s3, row, settings)
        except DomainError as error:
            if error.status != 422:
                raise
            update_task(connection, row, status="invalid")
            invalid = error
        if invalid is None:
            connection.execute(db.material.insert().values(
                id=key, ip_id=row["ip_id"], kind=row["kind"], filename=row["filename"], mime=row["mime"],
                bytes=row["size"], provider="minio", object_key=key, processing_state="ready",
                seed_namespace=actor.seed_namespace,
            ))
            _, tags = materials.save_labels(connection, actor, key, row["tags"])
            update_task(connection, row, status="ready")
            audit(connection, actor, "material.upload", "material", key, ip_id=row["ip_id"],
                  after={"kind": row["kind"], "bytes": row["size"], "tags": tags, "provider": "minio"})
    if invalid:
        raise invalid
    return {"id": key}
