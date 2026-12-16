"""Stage only tracked application code and fresh build assets, never databases or local settings."""
from pathlib import Path
from shutil import copyfile
from subprocess import check_output
import sys

root = Path(__file__).resolve().parents[1]
target = Path(sys.argv[1]).resolve()
target.mkdir(parents=True, exist_ok=False)
dist = root / "frontend/dist"
paths = check_output(["git", "ls-files", "-z", "backend/app", "backend/migrations", "backend/mocks",
                      "backend/seeds"], cwd=root).decode().split("\0")
files = [root / path for path in paths if path.endswith(".py")]
files += [root / name for name in ("backend/requirements.txt", "backend/alembic.ini",
                                   "start_trial.py", "docs/PERSONAL-TRIAL.md", "docs/V3-PLAN.md")]
files.append(dist / "index.html")
files += [p for p in (dist / "assets").iterdir() if p.suffix in (".js", ".css", ".woff2")]
for file in files:
    if file.is_symlink():
        raise ValueError("Unexpected link in trial inputs")
    out = target / file.relative_to(root)
    out.parent.mkdir(exist_ok=True, parents=True)
    copyfile(file, out)
(target / "README.txt").write_text(
    "筑作 V3.0 Alpha 1 本机演练包\n解压后使用 Python 3.11 或 3.12 运行 python start_trial.py --ai-preview\n"
    "首次启动需联网安装 Python 依赖。入口 http://127.0.0.1:15152/topics  用户名 operator\n"
    "详情见 docs/PERSONAL-TRIAL.md。禁止用于生产或存放真实客户资料。\n", encoding="utf-8-sig")
(target / "Start-Windows.cmd").write_bytes(
    b'@echo off\r\ncd /d "%~dp0"\r\npython start_trial.py --ai-preview\r\npause\r\n')
