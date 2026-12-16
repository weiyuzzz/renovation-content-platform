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
from seeds.trial_upgrade import upgrade, verify_backup
from seeds.rehearsal import BACKEND, prepare


def local_app(settings, dist, *, ai_preview=False):
    api = create_app(settings, ai_preview=ai_preview)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    api.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @api.get("/{route:path}", include_in_schema=False)
    def index(route: str):
        if route.split("/")[0] not in {"", "connections", "growth", "ips", "dashboard", "scripts",
                                      "schedule", "settings", "materials", "benchmark", "topics"}:
            raise HTTPException(404)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    return api


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=BACKEND.parent / "data" / "v3-personal-trial")
    parser.add_argument("--port", type=int, default=15152)
    parser.add_argument("--feishu", action="store_true", help="本次运行临时输入飞书只读应用参数")
    parser.add_argument("--douyin", action="store_true", help="本次运行临时输入抖音授权参数")
    parser.add_argument("--feishu-oauth", action="store_true", help="使用飞书用户授权读取")
    parser.add_argument("--douyin-oauth", action="store_true", help="使用抖音网页授权读取")
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--verify-backup", type=Path, help="在临时目录还原并验证已停服的演练备份，然后退出")
    recovery.add_argument("--upgrade-from", type=Path, help="复制并校验已停机的旧版 V2 个人演练目录")
    parser.add_argument("--install-only", action="store_true", help="完成安装或升级后退出")
    parser.add_argument("--ai-preview", action="store_true", help="启用 V3 离线选题建议")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("请指定有效端口。")
    if (args.feishu and args.feishu_oauth) or (args.douyin and args.douyin_oauth):
        parser.error("同一平台请选择一种授权方式。")
    dist = BACKEND.parent / "frontend" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("请先在 frontend 运行 npm ci 和 npm run build。")
    if args.verify_backup:
        try:
            total = verify_backup(args.verify_backup)
        except Exception:
            raise SystemExit("备份还原校验失败，请核对版本、停服状态、密钥、跟进数据、素材和临时空间。") from None
        print(f"备份还原校验通过，脚本 {total['script']} 份、客资 {total['sales_lead']} 条、跟进 {total['lead_follow']} 条。")
        return
    if args.upgrade_from:
        try:
            total = upgrade(args.upgrade_from, args.directory)
        except Exception:
            raise SystemExit("升级未完成，请检查源版本、停服状态、密钥、素材、磁盘和目标目录。请勿覆盖原库。") from None
        print(f"升级核对通过，脚本 {total['script']} 份、客资 {total['sales_lead']} 条。请使用原账号重新登录。")
        if args.install_only:
            return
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
    if args.install_only:
        print("本机演练环境初始化完成。")
        return
    api = local_app(settings, dist, ai_preview=args.ai_preview)
    api.state.trial_origin = f"http://127.0.0.1:{args.port}"
    credentials = api.state.trial_credentials
    if args.feishu or args.feishu_oauth:
        credentials.feishu_oauth_only = args.feishu_oauth
        credentials.feishu_app_id = SecretStr(getpass("飞书自建应用 App ID ").strip())
        credentials.feishu_app_secret = SecretStr(getpass("飞书 App Secret ").strip())
        credentials.feishu_app_token = SecretStr(getpass("多维表格 app_token ").strip())
        credentials.feishu_table_id = SecretStr(getpass("数据表 table_id ").strip())
    if args.douyin_oauth:
        credentials.douyin_handle = getpass("授权账号对应的抖音号 ").strip()
        credentials.douyin_client_key = SecretStr(getpass("抖音 client_key ").strip())
        credentials.douyin_client_secret = SecretStr(getpass("抖音 client_secret ").strip())
        credentials.douyin_access_token = credentials.douyin_open_id = None
    if args.douyin:
        credentials.douyin_handle = getpass("已授权账号对应的抖音号 ").strip()
        credentials.douyin_open_id = SecretStr(getpass("抖音 open_id ").strip())
        credentials.douyin_access_token = SecretStr(getpass("抖音 access_token ").strip())
    entry = "topics" if args.ai_preview else "connections"
    print(f"本机演练入口 http://127.0.0.1:{args.port}/{entry}   用户名 operator", flush=True)
    uvicorn.run(api, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
