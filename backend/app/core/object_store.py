from contextlib import contextmanager

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.services.common import DomainError


@contextmanager
def storage_errors():
    try:
        yield
    except ClientError as error:
        status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if status == 416:
            raise DomainError(416, "INVALID_MEDIA_RANGE", "文件读取范围无效。") from error
        raise DomainError(503, "OBJECT_STORE_UNAVAILABLE", "对象存储暂不可用，请稍后重试。") from error
    except BotoCoreError as error:
        raise DomainError(503, "OBJECT_STORE_UNAVAILABLE", "对象存储暂不可用，请稍后重试。") from error


class ObjectStore:
    def __init__(self, settings, *, probe=False):
        if not settings.minio_access_key or not settings.minio_secret_key:
            raise ValueError("Configure both MinIO access and secret keys.")
        self.bucket = settings.object_store_bucket
        self.s3 = boto3.client(
            "s3", endpoint_url=settings.minio_endpoint, region_name="us-east-1",
            aws_access_key_id=settings.minio_access_key.get_secret_value(),
            aws_secret_access_key=settings.minio_secret_key.get_secret_value(),
            config=Config(s3={"addressing_style": "path"}, connect_timeout=4, read_timeout=4 if probe else 60,
                          retries={"total_max_attempts": 1} if probe else None,
                          request_checksum_calculation="when_required", response_checksum_validation="when_required"),
        )

    @staticmethod
    def key(material_id, thumbnail=False):
        return f"materials/{material_id}/{'thumbnail.jpg' if thumbnail else 'original'}"

    def ensure_bucket(self):
        with storage_errors():
            try:
                self.s3.head_bucket(Bucket=self.bucket)
            except ClientError as error:
                if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 404:
                    raise
                try:
                    self.s3.create_bucket(Bucket=self.bucket)
                except ClientError as conflict:
                    if conflict.response.get("Error", {}).get("Code") != "BucketAlreadyOwnedByYou":
                        raise

    def begin(self, material_id, mime):
        self.ensure_bucket()
        with storage_errors():
            return self.s3.create_multipart_upload(Bucket=self.bucket, Key=self.key(material_id),
                                                   ContentType=mime)["UploadId"]

    def parts(self, material_id, upload_id):
        with storage_errors():
            return self.s3.list_parts(Bucket=self.bucket, Key=self.key(material_id), UploadId=upload_id).get("Parts", [])

    def put_part(self, material_id, upload_id, number, body):
        with storage_errors():
            self.s3.upload_part(Bucket=self.bucket, Key=self.key(material_id), UploadId=upload_id,
                                PartNumber=number, Body=body)

    def exists(self, material_id, thumbnail=False):
        with storage_errors():
            try:
                self.s3.head_object(Bucket=self.bucket, Key=self.key(material_id, thumbnail))
                return True
            except ClientError as error:
                if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                    return False
                raise

    def finish(self, material_id, upload_id, parts):
        with storage_errors():
            self.s3.complete_multipart_upload(
                Bucket=self.bucket, Key=self.key(material_id), UploadId=upload_id,
                MultipartUpload={"Parts": [{"PartNumber": item["PartNumber"], "ETag": item["ETag"]} for item in parts]},
            )

    def abort(self, material_id, upload_id):
        with storage_errors():
            try:
                self.s3.abort_multipart_upload(Bucket=self.bucket, Key=self.key(material_id), UploadId=upload_id)
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") != "NoSuchUpload":
                    raise

    def put_thumbnail(self, material_id, filename):
        with storage_errors(), filename.open("rb") as body:
            self.s3.put_object(Bucket=self.bucket, Key=self.key(material_id, True), Body=body, ContentType="image/jpeg")

    def read(self, material_id, thumbnail=False, byte_range=None):
        parameters = {"Range": byte_range} if byte_range else {}
        with storage_errors():
            return self.s3.get_object(Bucket=self.bucket, Key=self.key(material_id, thumbnail), **parameters)
