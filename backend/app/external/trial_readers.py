"""Opt-in read-only samples from fixed official endpoints. No OAuth flow or token persistence."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.client import HTTPException
import json
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.convert_drafts import FIELDS
from app.services.common import DomainError

BEIJING = timezone(timedelta(hours=8))


class Credentials(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRIAL_", hide_input_in_errors=True)
    feishu_app_id: SecretStr | None = None
    feishu_app_secret: SecretStr | None = None
    feishu_app_token: SecretStr | None = None
    feishu_table_id: SecretStr | None = None
    douyin_open_id: SecretStr | None = None
    douyin_access_token: SecretStr | None = None
    douyin_handle: str = ""

    def available(self):
        return dict(feishu=all((self.feishu_app_id, self.feishu_app_secret, self.feishu_app_token, self.feishu_table_id)),
                    douyin=all((self.douyin_open_id, self.douyin_access_token, self.douyin_handle.strip())))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(request):
    with build_opener(NoRedirect()).open(request, timeout=8) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError()
    return json.loads(data)


def text_field(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(v, dict) and isinstance(v.get("text"), str) for v in value):
        return "".join(v["text"] for v in value)
    raise DomainError(422, "FIELD_TYPE", "飞书列请使用文本或富文本，复杂字段请先导出为表格。")


def read_feishu(config):
    base = "https://open.feishu.cn/open-apis"
    token = config.feishu_app_token.get_secret_value()
    table = config.feishu_table_id.get_secret_value()
    if not all(s.isascii() and s.isalnum() for s in (token, table)):
        raise ValueError()
    auth = fetch(Request(base + "/auth/v3/tenant_access_token/internal", data=json.dumps({
        "app_id": config.feishu_app_id.get_secret_value(), "app_secret": config.feishu_app_secret.get_secret_value(),
    }).encode(), headers={"Content-Type": "application/json"}))
    if auth["code"] != 0:
        raise ValueError()
    endpoint = f"{base}/bitable/v1/apps/{token}/tables/{table}/records?page_size=100"
    report = fetch(Request(endpoint, headers={"Authorization": "Bearer " + auth["tenant_access_token"]}))
    if report["code"] != 0:
        raise ValueError()
    data = report["data"]
    rows = []
    for row in data.get("items", []):
        fields = {name: text_field(row["fields"].get(name)) for name in FIELDS.values() if name != "记录ID"}
        rows.append({**fields, "记录ID": row["record_id"]})
    return "table-" + sha256(table.encode()).hexdigest(), rows, bool(data.get("has_more"))


def read_douyin(config):
    params = urlencode(dict(open_id=config.douyin_open_id.get_secret_value(), count=20, cursor=0))
    endpoint = "https://open.douyin.com/api/douyin/v1/video/video_list/?" + params
    result = fetch(Request(endpoint, headers={"access-token": config.douyin_access_token.get_secret_value()}))
    data = result["data"]
    if data.get("error_code", result.get("extra", {}).get("error_code")) != 0:
        raise ValueError()
    observed = datetime.now(BEIJING).replace(microsecond=0).isoformat()
    rows = []
    for record in data.get("list", []):
        stats = record.get("statistics") or {}
        rows.append({"抖音号": config.douyin_handle.strip(), "作品ID": record["item_id"],
                     "采集时间": observed, "播放量": stats.get("play_count"), "点赞数": stats.get("digg_count"),
                     "评论数": stats.get("comment_count")})
    return "douyin", rows, bool(data.get("has_more"))


def read(provider, config):
    if not config.available()[provider]:
        raise DomainError(409, "NOT_CONFIGURED", "尚未配置平台授权，可使用导出文件试用。")
    try:
        return read_feishu(config) if provider == "feishu" else read_douyin(config)
    except DomainError:
        raise
    except (HTTPException, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise DomainError(502, "READ_FAILED", "平台读取失败，请核对网络、授权范围、凭据有效期和返回格式。") from None
