"""Run once with temporary bucket administration rights before accepting media."""
import argparse
from app.core.config import Settings
from app.core.object_store import ObjectStore


def verify(store, enable=False):
    if enable:
        store.s3.put_bucket_versioning(Bucket=store.bucket, VersioningConfiguration={"Status": "Enabled"})
    if store.s3.get_bucket_versioning(Bucket=store.bucket).get("Status") != "Enabled":
        raise SystemExit("目标桶未启用版本管理。")
    print("已确认目标桶启用版本管理。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", action="store_true")
    args = parser.parse_args()
    config = Settings()
    config.validate_startup()
    if not config.minio_endpoint:
        parser.error("请配置对象存储。")
    verify(ObjectStore(config), args.enable)
