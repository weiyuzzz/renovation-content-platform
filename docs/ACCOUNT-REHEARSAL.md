# 独立账号演练和数据切换

本版可以在没有飞书租户和抖音授权时验证独立账号、权限、草稿导入和人工发布。所有示例均用合成数据。正式库从空库初始化，绝不搬运演练库、演练账号、测试文件或会话。

## 选择运行方式

| 方式 | 启动入口 | 身份和数据 |
| --- | --- | --- |
| Mock 工作台 | 在 backend 运行 `python -m seeds.preview` | 选测试身份，数据标记为 p0-demo-v1，接口前缀 /api/v1/mock/workspace |
| 本地独立账号演练 | 在 backend 运行 `python -m seeds.rehearsal` | 密码登录，独立 SQLite 和素材目录，使用 /api/v1/workspace |
| 部署到预发布或生产 | MySQL 空库迁移并运行 `python -m app.bootstrap` | 独立密码及权限，初始没有业务数据或有效词条，使用 /api/v1/workspace |

每种方式都使用同一份前端构建。浏览器启动时读取 `GET /api/v1/runtime`，按服务端选择的模式加载工作台。读取失败时只显示重试，不回落到测试身份。切换环境请重新打开页面。

## 本地快速演练

在项目根目录使用 PowerShell，Python 3.11 或 3.12、Node.js 22.12+，本地处理素材时安装 FFmpeg。

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:REHEARSAL_PASSWORD = [Net.NetworkCredential]::new('', (Read-Host '设置首次演练密码（至少 12 位）' -AsSecureString)).Password
try { .\.venv\Scripts\python.exe -m seeds.rehearsal } finally { Remove-Item Env:REHEARSAL_PASSWORD }
```

另开一个终端，在项目根目录执行以下命令。

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

打开 http://127.0.0.1:5173 ，使用 `operator` 和首次设置的密码登录。数据保存在 Git 忽略的 `data/growth-rehearsal/`，重启不会重置密码或重新写入演练数据。需要新一轮演练可另传 `--directory ../data/growth-rehearsal-2`。该命令只用本地 SQLite，不连接 APP_DB_HOST。

1. 在「系统设置 → 飞书迁移」选择 [示例文件](../tests/fixtures/draft-v1.json)，运行预检。首次可导入 1 条，再次预检应显示 1 条已存在。
2. 进入「用户与授权」创建编导并授予演练 IP 1，使用另一个浏览器会话验证只能看到该 IP。更改授权或重设密码后旧会话失效。
3. 用编导打开「演练稿 · 瓷砖验收」。正文含“演练禁词”时提交应被拦截。删除该词，保存并提交。操盘手审核、定稿、排期。
4. 人工登记历史发布，例如北京 2025-09-20 12:00。观察时间分别填写 9 月 21、23、27 日的实际时刻，测试播放量可用 0、12、34。按实际发布日筛选，看板七日均播应为 34。
5. 解绑后给 IP 换一个演练抖音号，之前成片仍属原账号。切回原账号会复用原平台账号 ID。

## 将导出文件转成草稿

在 backend 目录中运行本地转换。无需网络、数据库和平台凭据。输出目录必须是新目录，避免覆盖上一批。

```powershell
.\.venv\Scripts\python.exe -m app.convert_drafts ../tests/fixtures/drafts.csv --table rehearsal-only --output ../data/drafts-01
```

读取 UTF-8 CSV（可带 BOM），必需列为记录ID、IP标准名、标题、主体内容。可选列为内容提供方、施工阶段、内容开头、中段内容、内容结尾、违禁词核查表、封面标题参考、视频标签参考，以及抖音、小红书、朋友圈各自的文案和备选标题。核查表、标签和备选标题按单元格内换行拆分，平台文案保留整段。未知列只列出名称，不导入。请先检查这些列是否涉及历史状态、附件、人员或版本。

表头有差异时传入 `--columns ../data/columns.json`。以下仅为示例，完整字段见 [转换器 FIELDS](../backend/app/convert_drafts.py)。

```json
{"source_key":"原记录编号","ip_key":"账号标准名","title":"选题标题","main_content":"原稿","platform_copy.douyin":"作品描述"}
```

每个源表使用固定的 `--table` 标识，避免使用导出日期。源记录必须有稳定且唯一的字符串键。保留前导零。空键、重复键和损坏的 CSV 会终止转换。每批最多 200 行且不超过 3 MB，逐批选择文件、预检、核对各 IP 行数、下载报告、导入。事务边界是一个批次。相同键和内容重跑跳过，内容冲突拒绝覆盖，先处理差异再重跑。预发布和正式环境拒绝示例标识 rehearsal-only。

## 拿到资料后切换

1. 先在独立预发布环境准备 MySQL、对象存储、HTTPS、备份。按 [环境隔离](ENVIRONMENT-ISOLATION.md) 设置 APP_ENVIRONMENT、专用数据库连接及私有桶。关闭 APP_ENABLE_MOCK_DATA，移除测试会话和本地素材配置。仓库默认 compose.yaml 供开发联测，不能直接作为生产配置。
2. 在 backend 执行 `python -m alembic upgrade head`。仅在新库一次性通过安全环境变量注入 BOOTSTRAP_USERNAME 与 BOOTSTRAP_PASSWORD，运行 `python -m app.bootstrap` 后清除变量。账号名以小写字母开头，限 3–80 位小写字母、数字、点、短横线或下划线，密码 12–128 位。运行 `python -m uvicorn app.main:app`，通过 HTTPS 反向代理访问。预发布和生产 Cookie 强制 Secure。
3. 先建标准 IP、账号、授权、档案负责人和绑定抖音号。负责人和授权分别设置。操盘手发布经过业务核对的有效通用词库。独立空库初始词库没有有效规则，不能提交审核。
4. 用脱敏样本确认列名、来源键、IP 标准名、必填、历史状态和附件范围。此版本仅写入草稿。对历史审批、人员、原附件和已发布关系需要另行映射，不得据此宣布全量迁移。保留原始导出和校验值，不把原始数据提交到 Git。
5. 预发布抽检、权限回归、单 IP 全流程和看板人工对账通过后，在独立正式库重复初始化与导入。切换前留存备份、确认唯一写入方和回退窗口。发现差异先停止写入，保留批次报告，使用隔离恢复副本核对后再决定恢复。恢复副本启用前清空 user_session 中的历史会话。

Q01–Q12 尚未得到甲方确认的字段、审批口径、播放窗口与部署验收保持待确认。当前独立账号无需开启飞书免登，平台 API 和广告操作未启用。
