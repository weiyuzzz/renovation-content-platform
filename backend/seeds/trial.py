"""Serve the compiled UI and the isolated account rehearsal on one loopback port."""
import argparse
from getpass import getpass
from os import environ
from pydantic import SecretStr
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

from app.main import create_app
from seeds.rehearsal import BACKEND, prepare


def local_app(settings, dist):
    api = create_app(settings)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    api.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @api.get("/{route:path}", include_in_schema=False)
    def index(route: str):
        if route.split("/")[0] not in {"", "connections", "growth", "ips", "dashboard", "scripts",
                                      "schedule", "settings", "materials", "benchmark", "topics"}:
            raise HTTPException(404)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})
    return api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=BACKEND.parent / "data" / "v2-personal-trial")
    parser.add_argument("--port", type=int, default=15152)
    parser.add_argument("--feishu", action="store_true", help="本次运行临时输入飞书只读应用参数")
    parser.add_argument("--douyin", action="store_true", help="本次运行临时输入抖音授权参数")
    args = parser.parse_args()
    dist = BACKEND.parent / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("请先在 frontend 运行 npm ci 和 npm run build。")
    password = environ.pop("REHEARSAL_PASSWORD", "")
    if not password and not (args.directory / "accounts_test.sqlite").exists():
        password = getpass("为本机演练账号 operator 设置密码（12–128 个字符） ")
        if password != getpass("再次输入密码 "):
            raise SystemExit("密码不一致，请重新启动。")
    if password and (not 12 <= len(password) <= 128 or not password.strip()):
        raise SystemExit("密码须为 12–128 个字符，不能全为空格。")
    try:
        settings = prepare(args.directory, password)
    except ValueError as error:
        raise SystemExit(f"初始化演练失败。{error}") from None
    api = local_app(settings, dist)
    credentials = api.state.trial_credentials
    if args.feishu:
        credentials.feishu_app_id = SecretStr(getpass("飞书自建应用 App ID ").strip())
        credentials.feishu_app_secret = SecretStr(getpass("飞书 App Secret ").strip())
        credentials.feishu_app_token = SecretStr(getpass("多维表格 app_token ").strip())
        credentials.feishu_table_id = SecretStr(getpass("数据表 table_id ").strip())
    if args.douyin:
        credentials.douyin_handle = getpass("已授权账号对应的抖音号 ").strip()
        credentials.douyin_open_id = SecretStr(getpass("抖音 open_id ").strip())
        credentials.douyin_access_token = SecretStr(getpass("抖音 access_token ").strip())
    print(f"本机演练入口 http://127.0.0.1:{args.port}/connections   用户名 operator", flush=True)
    uvicorn.run(api, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
