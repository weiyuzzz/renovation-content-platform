from pathlib import Path

MEDIA_DIR = Path(__file__).resolve().with_name("media")
MEDIA_TYPES = {
    "mock-overview.png": "image/png",
    "mock-cover.png": "image/png",
    "mock-inspection.mp4": "video/mp4",
}
