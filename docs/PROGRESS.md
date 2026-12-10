# 项目进度

## 2026-12-10 · S0

| 任务 | 工作记录 | 状态 |
| --- | --- | --- |
| S0-01 | 核对 D 盘目录与开发环境。完整读取 V1.0 正文、11 节及全部表格，原文校验副本保存在 `reference/`。 | 已完成 |
| S0-02 | 完成基线提取、总体架构、ER/数据字典、REST 合同、集成与确认清单。 | 已完成 |
| S0-03 | 完成 P0 工单、依赖、估算及模块验收条件。 | 已完成 |
| S0-04 | 初始化本地 Git main 分支；完成 Vue、FastAPI、SQLAlchemy、Alembic、Compose、健康检查和连通性测试骨架。已生成随机本地开发凭据并置于 Git 忽略的 `.env`。 | 已完成 |
| S0-05 | 通过前后端本机启动、真实 MySQL 就绪与断库、迁移入口、浏览器及配置验证。Docker 引擎缺失，整栈容器启动及容器内组件运行验收待有引擎后执行。 | 本机验证通过，容器验收待验证 |

## 实际验证

| 项目 | 运行方式与结果 |
| --- | --- |
| Windows 环境 | Git 2.56.0、Python 3.11.9、Node.js 24.14.0、npm 11.9.0。 |
| 后端测试 | `python -m pytest -q`，5 项通过。测试夹具覆盖进程存活、显式跳过、缺配置、数据库成功及异常。 |
| 前端构建 | `npm run build`，Vue 类型检查和 Vite 构建通过。 |
| HTTP 连通 | Vite :5173 和 FastAPI :8000 实际启动，`node scripts/smoke.mjs` 通过。直连与同源代理探针均为 200，OpenAPI JSON 为 200。纯本机 smoke 的就绪检查显式标记 `database: skipped`。 |
| 浏览器 | Playwright 验证页面出现“API 已连接”。实际停止后端后点击“重新检查”出现“无法连接 API”，重启后再验证恢复到已连接，点击复查得到 HTTP 200。 |
| 真实 MySQL | 使用 Oracle 官方校验值校验的 Windows MySQL 8.4.13 ZIP，在临时数据目录启动，用测试账号验证 `SELECT 1`，`alembic upgrade head` 成功（S0 无业务 revision）。实际 HTTP 就绪为 200/`database: ok`；停止 MySQL 后为 503，存活接口仍为 200。独立测试实例及临时数据已关闭并清理。 |
| Compose | 独立 Compose CLI v5.8.1 验证 `config --quiet` 默认配置及 `assets`、`queue` 同开配置通过。调用 `up --build --wait` 时 Windows `docker_engine` 命名管道不存在；镜像构建、Compose 容器整栈、容器内 MinIO、Redis 和 FFmpeg 待有运行环境后验证。 |
| 外部平台 | 飞书、抖音、巨量、竞品系统处于授权和样本待确认状态。S0 使用隔离开发数据完成框架验证，外部接口与历史迁移待后续验收。 |
| 文档 | 核对约定的 11 份项目 Markdown、内部文档链接、16 项后续开发任务及 16 个验收用例。 |

下一阶段建议从 T01–T04 及飞书样本核对开始。后续开发状态见 [TASKS.md](TASKS.md)，技术决策及需甲方确认的问题见 [DECISIONS.md](DECISIONS.md)。


## 2026-12-10 · P0 早期开发数据与适配器

| 验证 | 实际结果 |
| --- | --- |
| 自动化回归 | `python -m pytest -q` 共 14 项通过。覆盖正常读写、真实零值与空值、重复键、冲突、坏关联、回滚、越权、非法状态及生产模式。 |
| 开发种子 | 临时 MySQL 8.4.13 空库以 `python -m seeds init` 实际迁移 24 张表。以 CLI 核对 10 人、5 角色、11 IP、100 脚本、30 审核和 30 版本、50 素材、20 竞品账号和 100 视频、50 选题、100 排期和 100 成片、300 首/三/七日快照、9 违禁词及 469 审计。二次初始化无重复。 |
| MySQL + HTTP | 实际启动 FastAPI，验证带 Mock 标签的飞书读与导入、重复跳过、竞品读适配器和人工 JSON 导入、抖音人工登记、重试与三个播放节点。无外部 API 调用。 |
| 重置与环境隔离 | 在临时测试库真实重置恢复基线，并验证生产模式命令退出码 2。回归测试还检查非种子记录保留、生产 OpenAPI 排除 Mock 路由。数据库关闭后就绪为 HTTP 503，存活仍为 200。 |
| 测试媒体 | FFmpeg 生成两张 PNG 和一段 H.264/MP4，并解码检查 MP4。HTTP 测试通过 MIME、二进制特征和跨 IP 拒绝验证。 |
| 待验证 | Compose 可解析；本机 Docker 引擎仍缺失，容器整栈待验证。飞书历史真实迁移、竞品真实协议、抖音读取与巨量能力仍待样本或授权。 |

正式认证及授权、UI 和后续范围继续按 [TASKS.md](TASKS.md)推进。当前字段、规则和授权缺口见 [DATA-MAPPING.md](DATA-MAPPING.md) 和 [QUESTIONS.md](QUESTIONS.md)。
