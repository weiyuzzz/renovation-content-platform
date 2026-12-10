# 家装多 IP 内容投放管理平台

当前交付 S0 基础工程及 P0 开发数据、Mock 导入和抖音人工登记后端。最小 Web 页查看 API 连通性。P0 范围、架构和开发路线见 `docs/`。

```text
backend/      FastAPI、SQLAlchemy、Alembic、Pytest
frontend/     Vue 3、TypeScript、Vite、Element Plus、ECharts 依赖
docs/         P0、架构、ER 数据字典、接口、任务、验收、决策、集成、进度
infra/minio/  MinIO 社区版上游源码构建
scripts/      前后端 HTTP 连通性 smoke test
reference/    本地 V1.0 原文，Git 忽略
compose.yaml MySQL、API、Web 和可选 MinIO、Redis
```

## Docker Compose

在项目根目录使用已运行的 Docker Engine 与 Compose V2 或更新版本。

1. 将 `.env.example` 复制为 `.env`。填写不同的 `MYSQL_PASSWORD` 和 `MYSQL_ROOT_PASSWORD`。启用素材环境时填写 MinIO 用户和密码。
2. 执行下列命令。

```powershell
docker compose config --quiet
docker compose up --build --wait
docker compose ps
```

访问 [Web](http://127.0.0.1:5173/) 或 [OpenAPI 界面](http://127.0.0.1:8000/docs)。在宿主机运行 Node 命令验证。默认数据库仅在容器网络内访问。

```powershell
node scripts/smoke.mjs
Invoke-RestMethod http://127.0.0.1:8000/api/v1/ready
docker compose exec api python -m alembic upgrade head
```

启动选配服务时，可用 `docker compose --profile assets --profile queue up --build --wait`。MinIO profile 从上游固定发行版本构建开发镜像。MySQL 与选配服务的数据保存在命名卷。停止开发环境用 `docker compose down`。FFmpeg 随 API 镜像安装；在容器运行后可用 `docker compose exec api ffmpeg -version` 验证。

## Windows 本机 smoke 环境

要求 Python 3.11 和 Node.js 22.12+，建议 Node.js 24。两终端都从项目根目录开始。后端的 `APP_CHECK_DATABASE=false` 明确跳过 MySQL，就绪响应显示 `database: skipped`。

终端 1

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:APP_CHECK_DATABASE = 'false'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

终端 2

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

从根目录跑联通检查 `node scripts/smoke.mjs`。测试后端用 `cd backend` 后运行 `.\.venv\Scripts\python.exe -m pytest -q`，构建前端用 `cd frontend` 后运行 `npm.cmd run build`。本机若需连 MySQL，去掉跳过设置并配置 `APP_DB_HOST`、`APP_DB_PORT`、`APP_DB_USER`、`APP_DB_PASSWORD`、`APP_DB_NAME`。Alembic 已包含开发数据所需的首个基础 revision。


## P0 种子与 Mock 接口

当前 D 盘项目开发环境的 `.env` 已设置 `ENABLE_MOCK_DATA=true`。首次复制环境模板的开发者需开启这个开关。Compose 使用 `content_platform_dev`；保持开发/测试库与生产库隔离。CLI 和 Mock 路由同时检查环境、开关与数据库后缀。开发用 `_dev`，测试用 `_test`，生产模式始终拒绝。

```powershell
docker compose up --build --wait
$seed = docker compose exec -T api python -m seeds init | ConvertFrom-Json
$mockHeaders = @{ 'X-Mock-User-Id' = $seed.mock_operator_id }
Invoke-RestMethod http://127.0.0.1:8000/api/v1/mock/feishu/scripts -Headers $mockHeaders
```

初始化自动执行 Alembic。同一数据集重跑 `init` 保留修改；执行 `docker compose exec -T api python -m seeds reset` 则按种子标识清理并重建数据，包含通过 Mock 流程创建的记录。重置在单事务内完成。

使用本机 MySQL 时，在 `backend/` 配置独立的 `APP_DB_HOST/PORT/USER/PASSWORD/NAME`，设置 `APP_ENVIRONMENT=development`、`APP_ENABLE_MOCK_DATA=true`、`APP_CHECK_DATABASE=true`。运行 `.\.venv\Scripts\python.exe -m seeds init` 或 `-m seeds reset`，再启动本机 FastAPI。测试身份从 `init` 输出获取，仅供开发路由使用。

`backend/seeds/` 生成数据库基线，`backend/mocks/` 包含模拟适配器及测试媒体，`tests/fixtures/` 保存 API 边界样本。Mock 合同、暂定字段和甲方确认项见 [API](docs/API.md#开发环境已实现的-mock-合同)、[DATA-MAPPING](docs/DATA-MAPPING.md) 和 [QUESTIONS](docs/QUESTIONS.md)。
