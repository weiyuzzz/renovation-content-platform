from pathlib import Path
import subprocess

from app.services.common import DomainError

MAX_BYTES = 2 * 1024**3
FORMATS = {
    "image/jpeg": ("image2", "mjpeg"),
    "image/png": ("image2", "png"),
    "image/webp": ("image2", "webp"),
    "video/mp4": ("mov", None),
}


def thumbnail(ffmpeg, source: Path, destination: Path, mime):
    demuxer, decoder = FORMATS[mime]
    options = ["-pattern_type", "none", "-c:v", decoder] if decoder else ["-enable_drefs", "0"]
    arguments = [
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file,pipe",
        "-f", demuxer, *options, "-threads", "1", "-i", str(source),
        "-map", "0:v:0", "-an", "-frames:v", "1", "-filter_threads", "1",
        "-vf", "scale=480:270:force_original_aspect_ratio=decrease", "-threads", "1",
        "-f", "image2", "-update", "1", str(destination),
    ]
    try:
        result = subprocess.run(arguments, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=35, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DomainError(503, "MEDIA_PROCESSING_UNAVAILABLE", "缩略图处理暂不可用，请稍后重试。") from error
    if result.returncode or not destination.is_file() or not destination.stat().st_size:
        raise DomainError(422, "INVALID_MEDIA", "无法解码文件，请检查实际格式或文件是否损坏。")


def matches_signature(source, mime):
    with source.open("rb") as file:
        head = file.read(12)
    return {
        "image/jpeg": head.startswith(b"\xff\xd8\xff"),
        "image/png": head.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP",
        "video/mp4": head[4:8] == b"ftyp",
    }[mime]
