"""Start the personal trial from a built checkout or an extracted CI artifact."""
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main():
    if sys.version_info < (3, 11):
        raise SystemExit("请使用 Python 3.11 或 3.12。")
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("请先在 frontend 目录运行 npm ci 和 npm run build，或解压 GitHub Actions 的试用包。")
    env = ROOT / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    requirements = ROOT / "backend/requirements.txt"
    marker = env / "trial-dependencies"
    digest = sha256(requirements.read_bytes()).hexdigest()
    public = {k: v for k, v in os.environ.items() if not k.upper().startswith(("TRIAL_", "REHEARSAL_", "APP_"))}
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True, env=public)
    if not marker.is_file() or marker.read_text() != digest:
        print("正在为本机演练安装 Python 依赖…", flush=True)
        subprocess.run([str(python), "-m", "pip", "install", "-r", str(requirements)], check=True, env=public)
        marker.write_text(digest)
    try:
        return subprocess.call([str(python), "-m", "seeds.trial", *sys.argv[1:]], cwd=ROOT / "backend")
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
