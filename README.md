# 家装多 IP 内容投放管理平台

[V3.0 Alpha 1 个人试用与接入指南](docs/PERSONAL-TRIAL.md) · 本机演练飞书脚本、抖音播放、巨量消耗及企微客资。
[V3 开发准备与验收范围](docs/V3-PLAN.md) · 通过 `python start_trial.py --ai-preview` 启用独立本机模板演练。选题池支持结构复盘、选题推荐与模拟模型授权、用量、人工采纳演练。未接入真实模型。

选题池的「模型配置与提示词模板」支持按 IP 试评四个样例、发布和载入历史版本。GPT 方案仅作接口模拟。部署工具与隔离演练见[发布与监控](docs/DEPLOYMENT.md)。

二期请使用独立目录，先阅读 [投放与客资演练](docs/GROWTH.md)。
V1.0 RC3 隔离演练请先阅读 [候选版说明](docs/RELEASE-V1.md) 和 [独立账号启动步骤](docs/ACCOUNT-REHEARSAL.md)。

P0 已支持 Mock 工作台及独立账号工作台。优先阅读 [零外部依赖的账号演练、CSV 转换与切换指南](docs/ACCOUNT-REHEARSAL.md)。正式环境接入和验收仍需核对实际样本、权限与部署配置。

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
$env:APP_ENVIRONMENT = 'development'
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


## S1 开发工作台

在已开启 `ENABLE_MOCK_DATA=true` 并初始化种子的开发环境访问 Web 首页。选择操盘手、老板或编导测试身份，进入 IP 档案。操盘手可增改档案，老板只读全量档案，编导只读已分配档案。切换身份通过页面右上角退出后重新选择，开发会话由 API 管理。

本轮新增的前端规范记录在 [PRODUCT.md](PRODUCT.md) 与 [DESIGN.md](DESIGN.md)。API 的测试环境需要升级到迁移头；`python -m seeds init` 会执行迁移，并保留已有种子和开发编辑。

## 脚本工坊与排期演示

在隔离开发环境初始化种子后访问工作台的「脚本工坊」。用编导写稿、检测和提交，再切换操盘手退回或通过。通过后可把当前版本安排到「排期日历」。可用“测试最高承诺”验证高风险阻断，用“测试排名领先”验证中风险说明。前端演示仅在开发会话下使用。


### 开发素材库

开发工作台 `/materials` 使用现有测试身份。宿主机运行后端时，通过 `APP_MOCK_MATERIAL_DIRECTORY` 指向单独的私有开发目录，`APP_FFMPEG_BINARY` 可指定 FFmpeg 可执行文件，默认从 `PATH` 查找 `ffmpeg`。Compose 的 API 容器已安装 FFmpeg，开发素材保存在独立命名卷。使用现有 Alembic/种子初始化流程应用素材标签迁移；已有脚本和素材记录可继续读取。数据库种子重置只处理数据库行，上传文件的清理策略待确认。


### 开启开发 MinIO 分片

在本地 `.env` 中设置 `MATERIAL_MINIO_ENDPOINT=http://minio:9000`、`MINIO_ROOT_USER` 和 `MINIO_ROOT_PASSWORD`，可选 `MATERIAL_MINIO_BUCKET`，默认 `content-materials-dev`。运行 `docker compose --profile assets up --build`，并按已有迁移／种子流程升级数据库。接入本机 MinIO 时，后端使用 `APP_MINIO_ENDPOINT`、`APP_MINIO_ACCESS_KEY`、`APP_MINIO_SECRET_KEY`、`APP_MINIO_BUCKET`。初次上传可创建开发私有桶。目标运行环境可预置私有桶和专用服务账号。浏览器使用安全来源（HTTPS 或 localhost）计算 SHA-256。

相同 IP、素材类型和原文件可在最近一次开始后的 24 小时内重复选择以续传。过期任务再次选择时会重新建立上传；无人继续的暂存分片清理由存储生命周期管理。正式运维需配置和验证该规则。

## 无 Docker 的本机模拟演示

后端使用 Python 3.12，前端使用 Node.js 22.12 或更新版本。视频上传需要本机 FFmpeg。后端启动时在项目根目录的 `data/preview` 创建隔离 SQLite 库，应用迁移并补齐种子。再次启动会保留演示编辑。

从项目根目录进入后端，在终端一执行：

```sh
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m seeds.preview
```

从项目根目录进入前端，在终端二执行：

```sh
cd frontend
npm ci
npm run dev
```

打开 [工作台](http://127.0.0.1:5173/)，选择操盘手查看「对标与选题」及「系统设置」。后端仅监听本机。使用不同端口时，通过 `seeds.preview --port` 和前端 `API_PROXY_TARGET` 配对配置。该方式用于开发演示和自动验证。MySQL、MinIO 和实际账号仍走各自的部署与验收流程。

## 模拟授权与恢复回归

在工作台选择操盘手，从「系统设置」进入「用户与授权」。修改测试账号的启用状态、角色或 IP 授权会撤销该账号的会话。可在登录页的「更多测试账号」切到新建账号核对授权范围。

有 Docker Engine 和 Node.js 时，在仓库根目录执行：

```sh
bash scripts/rehearse-compose-recovery.sh
```

脚本使用两个随机名称的 Compose 项目、独立数据库和对象卷以及随机临时凭据。默认占用本机 55000–55003、55010–55013 端口，可用 `P0_RECOVERY_PORT_BASE` 调整。演练包含初次部署、MySQL 故障及恢复、模拟素材续传、已有库迁移、逻辑备份及停写后的对象卷备份，最后在新环境核对账号授权、脚本引用以及素材原件和缩略图哈希。退出时清理本次测试项目、卷和临时文件。MinIO 卷备份仅适用于此次同版本隔离恢复演练。

浏览器用例需先启动一套隔离的模拟工作台，在根目录执行：

```sh
npm --prefix frontend ci
(cd frontend && npx playwright install chromium)
node frontend/tests/workspace.mjs
```

通过 `P0_BROWSER_URL` 配置测试地址，可用 `P0_BROWSER_ARTIFACTS` 保存桌面和移动截图。GitHub Actions 的 `P0 regression` 分别运行浏览器回归和 Compose 恢复。
