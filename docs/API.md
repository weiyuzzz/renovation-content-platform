# REST API 规范

当前独立账号接口、数据切换与验证步骤见 [独立账号演练](ACCOUNT-REHEARSAL.md)。下文早期开发记录保留用于追踪。

S0 已实现 `GET /api/v1/health` 和 `GET /api/v1/ready`。本轮在开发及测试环境增加显式标记的 Mock 路由。通用 P0 REST 合同仍需结合 [待确认事项](DECISIONS.md) 冻结。FastAPI 在 `/docs` 和 `/openapi.json` 输出当前已实现合同。

## 公共约定

- 资源 ID 为 UUID，外部 ID 为字符串。响应使用 JSON 和 snake_case；日期时间用 RFC 3339，日历查询使用半开区间与业务时区。
- 单资源成功返回对象，列表返回 `{items, page, page_size, total}`。默认 20 条，上限 100 条，使用稳定排序并以内部 ID 补齐并列。
- 新建返回 201，删除或退出 204；认证失败 401，缺全局动作权限 403，资源不存在或该 IP 对请求方不可见 404，状态/版本冲突 409，输入无效或合规阻断 422，限流 429，依赖不可用 503。
- 业务错误目标形状 `{error:{code,message,details},request_id}`。代码包括 `VALIDATION_ERROR`、`STATE_CONFLICT`、`REVISION_CONFLICT`、`COMPLIANCE_BLOCKED`、`EXTERNAL_ID_CONFLICT`、`IMPORT_CONFLICT`。不得返回凭据、栈或未授权记录。探针返回形状单独约定。
- 服务端会话采用 Cookie，写操作提交 CSRF token；资源 mutation 使用 `expected_revision`，过期返回 409。外部登记及导入用持久唯一源键识别重试，同键同内容返回原记录，同键异内容返回冲突，显式更正走单独动作并记审计。
- 权限按用户动作与 IP 归属判定，列表、单项、批量和聚合一致。审计记录操作者、动作、对象、请求 ID 及脱敏差异。探针免认证，不返回配置细节。

## S0 探针

| 请求 | 响应 |
| --- | --- |
| `GET /api/v1/health` | 200 `{"status":"ok","service":"content-platform-api"}`。表示 API 进程能响应。 |
| `GET /api/v1/ready` | 启用 DB 检查且连接成功返回 200 `{"status":"ready","checks":{"database":"ok"}}`；DB 缺配置或不可达返回 503，`status` 为 `unavailable`，`database` 为 `not_configured` 或 `unavailable`；显式无依赖 smoke 模式返回 200，`database` 为 `skipped`。 |

## 后续资源合同

下表路径统一追加在 `/api/v1`。R 编号与 [需求基线](PRD-P0.md) 一致。

| 需求 | 方法与路径 | 数据与动作 |
| --- | --- | --- |
| R01 | `POST /auth/login`，`GET /auth/me`，`POST /auth/logout` | 登录提交账号密码；返回用户、角色、IP 可见范围与 CSRF 信息；维护受控会话。 |
| R01 | `GET/POST /users`，`PATCH /users/{id}`，`GET /roles`，`PUT /users/{id}/roles`，`PUT /users/{id}/ip-grants` | 白名单角色与 IP ID；授权变更审计，停用撤销会话。 |
| R02 | `GET/POST /ips`，`GET/PATCH /ips/{id}`，`GET /ips/{id}/statistics`，`GET/POST /ips/{id}/platform-accounts`，`PATCH /ips/{id}/platform-accounts/{account_id}` | 档案、风格卡、账号映射和统计。IP 状态与归属校验。 |
| R03 | `GET/POST /scripts`，`GET/PATCH /scripts/{id}`，`PUT /scripts/{id}/materials` | `ip_id, title, content`；列表可按 IP、状态和关键字过滤；素材列表为 `{material_id,usage_position}`；冻结版本不可直接修改。 |
| R04 | `POST /scripts/{id}/transitions`，`GET /scripts/{id}/versions`，`GET /scripts/{id}/versions/{version_no}`，`GET /scripts/{id}/version-diff?from=1&to=2` | `action,expected_revision,reason?,compliance_scope?,medium_reason?`；命令提案为 submit、approve、return、revise，具体见 D02。排期/发布经各自命令联动。 |
| R05 | `POST /scripts/{id}/compliance-checks`，`GET /scripts/{id}/compliance-checks`，`GET/POST /forbidden-words`，`PATCH/DELETE /forbidden-words/{id}` | 按通用或本地推范围；返回词库版本、命中列表、风险与是否阻断，词条写操作生成新词库版本。 |
| R06 | `POST /material-uploads`，`POST /material-uploads/{id}/complete`，`GET /material-uploads/{id}` | 初始化提交 `ip_id,kind,filename,mime,bytes`，返回上传任务与受限分片授权；完成提交分片校验信息，返回包含处理状态的素材。 |
| R06 | `GET /materials`，`GET/PATCH /materials/{id}`，`POST /materials/bulk-tags`，`GET /materials/{id}/references`，`POST /materials/{id}/access-link`，`DELETE /materials/{id}`，`GET/POST /material-tags` | IP、类型、标签与关键字过滤；封面用 `kind=cover`；授权链接短时有效；有引用时拒绝删除。 |
| R07 | `GET/POST /benchmark-accounts`，`PATCH /benchmark-accounts/{id}`，`GET/POST /benchmark-videos`，`PATCH /benchmark-videos/{id}`，`GET/POST /benchmark-videos/{id}/analyses`，`PATCH /benchmark-analyses/{id}`，`GET/POST /topics`，`PATCH /topics/{id}` | 账号、爆款链接、人工拆解，选题持有 `analysis_id` 与目标 IP。保留数据来源和采集时间。 |
| R08 | `GET/POST /publish-plans`，`PATCH /publish-plans/{id}`，`POST /publish-plans/{id}/publication`，`GET /published-videos/{id}`，`PUT /published-videos/{id}/metrics/{milestone}` | `from,to,ip_id`；排期锁定 `version_id`；登记提交 `platform_account_id,external_video_id,url,published_at`；节点 1/3/7，含实际观察时间与人工来源。 |
| R09 | `GET /dashboard/overview`，`GET /dashboard/ip-comparison`，`GET /dashboard/alerts` | 查询时间窗与 IP；返回真实指标、有效样本、空值理由与应用相同过滤条件的下钻参数。 |
| R10 | `POST /imports/feishu/batches`，`GET /imports/feishu/batches/{id}`，`POST /imports/feishu/batches/{id}/commit`，`GET /imports/feishu/batches/{id}/errors` | 文件和模板版本、只预检、错误行展示、确认提交、重跑与对账。条件飞书入口另随授权和字段合同冻结。 |
| R11 | `GET /system/settings`，`PATCH /system/settings/{key}`，`GET /audit-logs` | 允许配置的键及类型由服务端定义；审计支持时间、IP、动作和对象筛选。 |

### 脚本流转

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> pending_review: 提交及合规扫描
    pending_review --> changes_requested: 退回及理由
    changes_requested --> pending_review: 重新提交新快照
    pending_review --> approved: 通过
    approved --> scheduled: 建立排期
    scheduled --> published: 人工登记
    approved --> draft: 发起复修及理由（待确认）
```

退回和复修附理由。已排期/发布版本、排期取消后的状态、重复成片和历史数据的修复规则按 D02/D12 定稿。对外服务读取不可变版本与重新提交结果，避免历史随草稿变化。

### 看板计算提案

账号均播为所选周期内已发布视频播放总量除以发布条数，包含未投流视频。缺观察数据时给出覆盖率，完整口径待 D05。爆款播放分支使用 7 日内播放与账号近 30 日基线的 3 倍比较；完播率 ≥40% 且留资 ≥5 的分支须有真实来源。产能同时保留周下限提示和实际/计划小于 80% 的提示。日环比用前一日同口径；零或缺基数标缺口，`±30%` 是否含边界由 D05 明确。


## 开发环境已实现的 Mock 合同

下列路径统一前缀为 `/api/v1/mock`。服务要求独立开发/测试数据库，且以 `X-Mock-User-Id` 传递种子身份。成功 JSON 带 `mode: mock`，HTTP 响应带 `X-Integration-Mode: mock`。管理员、生产登录与系统正式授权由 T01 实现。Mock 写操作目前限操盘手；素材读取仍按 IP 授权。

| 方法与路径 | 负载与行为 |
| --- | --- |
| `GET /feishu/scripts` | 读取 5 条虚构飞书脚本，返回已规范化的 11 字段。 |
| `POST /imports/feishu` | `{}` 从 Mock 读入，或传 `{"records":[...]}` 测试字段和异常；新行导入为草稿，返回 `created/skipped`。 |
| `GET /competitor` | 读取 20 个虚构账号和 100 条虚构视频。 |
| `POST /imports/competitor` | `{}` 使用 Mock 适配器。人工导入用 `{"source":"manual","data":{"accounts":[...],"videos":[...]}}`，样本见 `tests/fixtures/competitor-manual.json`。返回账号和视频的新增/跳过数。 |
| `GET /schedule-candidates` | 列出测试环境中当前已定稿且 IP 可排期的版本和抖音账号。 |
| `POST /publish-plans` | `version_id, scheduled_at`，确认审核版本及状态后建立仅用于开发的排期。 |
| `POST /publish-plans/{id}/publication` | `platform_account_id, external_video_id, url, published_at`；仅人工登记，校验 IP 与状态，首次 201，原样重试 200。 |
| `PUT /published-videos/{id}/metrics/{milestone}` | 1、3、7；提交 `observed_at, views, likes, comments, completion_rate`，缺值可留空，观察不能早于发布。重试保留同一记录，更正产生审计。 |
| `GET /materials/{id}/file` | 仅流式返回有真实测试文件且有权限访问的测试素材。使用测试素材 UUID，开发环境外路由不注册。 |

相同来源键和内容跳过；同批重复、同键异内容和非法状态返回 409；缺失关联或无效指标返回 422。当前 Mock 导入整批提交或回滚，正式飞书导入任务仍包括预检、错误报告、迁移审批和对账。


## S1 开发工作台接口

路径统一前缀为 `/api/v1/mock/workspace`，仅在原有 Mock 环境保护配置下注册。工作台使用 HttpOnly、SameSite=Strict 的会话 Cookie，有效期 8 小时。写请求通过 `X-CSRF-Token` 绑定同一会话；角色、测试数据集和 IP 权限从数据库重新校验。

| 方法与路径 | 行为 |
| --- | --- |
| `GET /accounts` | 提供操盘手、老板和编导三个可用种子身份。 |
| `POST /auth/login`、`GET /auth/session`、`POST /auth/logout` | 以 `account_id` 开发登录，读取用户角色和 CSRF token，退出撤销当前会话。 |
| `GET /ips`、`GET /ips/{id}` | 按权限返回档案、负责人、账号和汇总；单项越权返回 404。 |
| `POST /ips`、`PUT /ips/{id}` | 操盘手维护名称、人设、话题、负责人、状态、抖音号及周下限，写入审计；重复名称或账号返回 409。 |

负责人字段与 IP 授权仍按现有两项数据关系维护。开发接口当前通过现有 `user_ip_grant` 决定编导可见范围；正式账号密码、角色授权管理及最终权限矩阵由 T01/T02 与 D11 确认。

## 脚本主线开发接口

在 `/api/v1/mock/workspace` 下增加 `GET/POST /scripts`、`GET/PUT /scripts/{id}`、`POST /scripts/{id}/compliance`、`POST /scripts/{id}/transitions`、`GET /compliance/words`、`GET/POST /schedule`、`PATCH /schedule/{id}`。沿用开发会话、IP 范围和 CSRF 校验。草稿写入和流转带 `expected_revision`。提交内重新检测，锁定不可变快照。高风险、中风险无说明返回 409 并附检测结果；记录和审计同步落库。定稿后排期携带当前版本 ID，改期只能操作未发布记录。


### 开发工作台发布详情

以下路径均以 `/api/v1/mock/workspace` 开头，沿用开发会话、IP 权限和写入 CSRF。写入仅限操盘手。发布登记只记录已在人工作业中发布的视频。

| 方法与路径 | 契约 |
| --- | --- |
| `GET /schedule/{plan_id}/publication` | 返回 `plan, accounts, video, metrics`。已发布成片含内部 ID、抖音外部视频 ID、账号、链接、实际发布时间和来源。未发布时 `video=null`。账号选项只在操盘手打开未发布排期时返回。 |
| `POST /schedule/{plan_id}/publication` | 提交 `platform_account_id, external_video_id, url, published_at`。首次 201，原请求重试 200，冲突 409。同一事务推进脚本及排期状态并写入审计。 |
| `PUT /published-videos/{video_id}/metrics/{milestone}` | 节点为 1、3、7。提交 `observed_at, views, likes, comments, completion_rate`。计数接受整数或十进制整数字符串，完播率按 0–1 比例。观察时间早于发布返回 422。相同内容重试不重复写更正日志。 |

时间输入须带时区，读取以 UTC 返回，页面使用北京时间。按 1、3、7 固定顺序返回 `metrics`，`snapshot=null` 表示整个节点待回填。快照里的数值使用十进制字符串避免浏览器截断大整数，`null` 表示指标未提供，`"0"` 表示实际零值。真实统计窗口待 Q05 确认。


### 开发工作台运营看板

`GET /api/v1/mock/workspace/dashboard?start=2026-09-27&end=2026-10-11&ip_id=<uuid>`。日期必填，按北京时间闭区间解释，同日可查，最多 92 天。时间范围在查询时转为 UTC 半开区间。IP 可省略，默认查会话可见 IP；越权或未知 IP 返回 404。

- `planned` 按排期时间，`published` 按实际发布时间。各自按日期汇总至 `days`，无活动的日期返回 0。
- `playback` 按选定周期内实际发布的成片归组，从已有 1/3/7 日快照独立统计。节点含 `milestone, views, recorded`。当无已填播放量时 `views=null`。计数和汇总播放量保留十进制字符串，实际零值为 `"0"`。覆盖率分母为 `published`。
- `items` 包含计划或实际时间命中范围的去重排期、定稿版本、状态及已保存的播放量。节点没有快照时省略对应键，已存快照但未填写播放量时其 `views=null`。详情可通过内部 `plan_id` 打开，测试来源和实际观察时间在发布详情中显示。


同一接口另返回 `pending_reviews`（当前待审清单，随 IP 筛选），`comparison`（每个可见且选中的 IP 的周期计划数、实际发布数及各节点覆盖量），以及 `capacity`（筛选范围触及的北京时间自然周）。产能周输出 `start, end, complete, rows`。不完整或尚未结束的周只返回区间内计数。

产能行含 `planned, published, weekly_minimum, status, below_minimum, below_attainment`。计划条数低于当前档案下限、实际数/计划数严格低于 80% 分别提示。暂停或周不完整返回未判定。无下限时下限提示为 `null`，零排期时达成率提示为 `null`。这是开发试算，正式口径见 Q12。


### 开发工作台素材库与脚本引用

以下路径以 `/api/v1/mock/workspace` 开头。素材原件与缩略图通过同源会话授权，只有操盘手可上传和改标签。编导可查可见 IP，脚本仅能新增本 IP 的可用素材引用。

| 路径 | 开发契约 |
| --- | --- |
| `GET /materials` | 参数 `ip_id, kind, q, tags, ready, page, page_size`。多传 `tags` 时须全部匹配，关键字查文件名或标签。返回 `ips, items, total`。素材含受权文件地址、状态、标签与按脚本去重的引用数。 |
| `POST /materials` | 请求体直接发送文件，`Content-Type` 声明 MP4、JPEG、PNG 或 WebP。请求头 `X-Material-Metadata` 为经 URI 编码的 JSON，含 `ip_id,kind,filename,tags`，写请求需 CSRF。2 GiB 硬上限，服务端校验文件签名并用 FFmpeg 生成缩略图。成功返回 201 与内部 ID，处理失败可从表单重试。 |
| `PUT /materials/{id}/tags` | 替换标签，提交 `{"tags":["施工现场"]}`，写审计。 |
| `GET /materials/{id}/file`、`GET /materials/{id}/thumbnail` | 服务端重验 IP 权限。视频原件支持 HTTP Range。 |
| `POST /scripts`、`PUT /scripts/{id}` | 可选 `materials: [{material_id,usage_position}]`，省略时保留旧引用，空列表清空草稿引用。更新按 `expected_revision` 原子保存。读取返回当前草稿与各版本自己的引用；提交后冻结版本引用。 |

本轮开发使用私有本地目录。生产对象存储和分片协议继续按 R06 设计。


### 开发 MinIO 分片与素材管理

`/api/v1/mock/workspace/material-uploads` 下的接口要求开发会话，写请求需 CSRF，仅操盘手可管理自己的上传任务。

| 方法与路径 | 契约 |
| --- | --- |
| `POST /material-uploads` | 提交 `ip_id,kind,filename,mime,size,tags,hashes`。按 8 MiB 依次分片，`hashes` 为每片 SHA-256。返回 `id,part_size,received,status`。相同归属、文件和会话账号可重新选择原文件以继续任务。 |
| `GET /material-uploads/{id}` | 读取任务，`received` 以 MinIO 确认的分片为准。 |
| `PUT /material-uploads/{id}/parts/{number}` | 发送单片原始字节，从 1 开始编号。校验长度及 SHA-256，成功返回 204。 |
| `POST /material-uploads/{id}/complete` | 集齐分片后合并，校验文件并生成缩略图，返回素材 ID。相同任务重试保持幂等。 |

素材列表新增 `archived` 筛选，默认看在用素材，响应中的 `multipart` 表示是否配置 MinIO。 `PUT /materials/tags/batch` 传 `material_ids,tags`，单批最多 50 条，追加并归一去重，整批事务提交。 `GET /materials/{id}/references` 返回有权查看的脚本、草稿用途或版本号。 `PUT /materials/{id}/archive` 传 `archived: true/false`，可以恢复，存在草稿或历史版本引用时归档返回 409。

## 对标、选题与设置的开发会话接口

以下路径以 `/api/v1/mock/workspace` 为前缀。写操作需会话、CSRF 和服务端角色/IP 授权。

| 方法与路径 | 合同 |
| --- | --- |
| GET `/benchmark`、`/benchmark/videos/{id}` | 账号、带来源的采集记录和视频详情。列表支持 `q`（账号名或链接）、`source`、`account_id`、`offset`、`limit`。缺失指标为 `null`，计数为十进制字符串。 |
| POST `/benchmark/import` | 操盘手导入内置 Mock 或提交人工竞品 DTO，复用外部键及指纹去重。 |
| GET、POST `/benchmark/videos/{id}/analyses` | 读取当前 IP 范围内的拆解，提交目标 IP、钩子、分段、节奏、转化和结论。老板只读。 |
| POST `/benchmark/analyses/{id}/topics`、GET `/topics` | 拆解转待写选题，可按 IP 和状态查阅并返回关联脚本。 |
| PUT `/topics/{id}/status`、POST `/topics/{id}/script` | 更新待写、已排期或已废弃。未废弃选题可启动草稿，重复调用返回同一已有草稿。 |
| GET、POST `/settings/word-versions` | 查看当前或指定版本。操盘手按 `expected_version` 发布完整词条快照，或以 `restore_version` 恢复为一个新的版本。 |
| GET `/scripts/{id}/compliance-history` | 按 `scope`、`offset` 查看原词库版本、结果、命中和时间，遵守脚本读取权限。 |
| GET `/settings/audit` | 老板、操盘手查询。支持 `actor_id`、完整 `action`、`object_id`、起始包含和结束不包含的时间戳、`offset`。返回审计元数据。 |
| GET `/migration/feishu/sample` | 操盘手下载 `fixture-v1` JSON 示例。 |
| POST `/migration/feishu/preflight`、`/migration/feishu/apply` | `mapping_version=fixture-v1`。省略 `records` 读取内置 Mock，提供数组视为人工测试导入（每批最多 200 行）。报告含逐行问题、状态和按 IP 汇总。导入重新检查，任何错误拒绝整批。相同来源键和指纹重跑跳过，内容冲突拒绝。 |

## 测试账号与 IP 授权

- `GET /api/v1/mock/workspace/settings/users` 仅操盘手可读，返回测试账号、五类角色和 IP 选项。写操作需操盘手会话与 CSRF。
- `POST /api/v1/mock/workspace/settings/users` 接收 `username`、`display_name`、`enabled`、`roles`、`ip_ids`。更新使用 `PUT /api/v1/mock/workspace/settings/users/{id}`，用 `expected_revision` 替代账号名。授权与启停变化随事务撤销账号全部会话。所见版本已改变时拒绝覆盖，完全相同的重试可安全返回。
- `GET /api/v1/mock/workspace/accounts?all_accounts=true` 提供模拟登录页的可登录账号。原有默认角色快捷入口继续可用。
- 脚本和对标读取的 IP 项增加 `can_write`。兼任老板和编导时仍只写入已授权 IP。授权变更审计提供启用状态、角色代码和 IP ID 的前后值。

### 运营看板 #14 试算字段

`GET /api/v1/mock/workspace/dashboard` 在现有返回中加入 `trial_metrics`。应用相同日期、IP 筛选、登录角色和数据范围。时间归属按北京时间实际发布日，数据复用 `publish_plan`、`published_video`、`platform_account` 及 `video_metric_snapshot`，无需迁移。

| 字段 | 含义 |
| --- | --- |
| `alert_threshold_pct`、`breakout_min_samples`、`breakout_multiplier` | 当前开发试算参数 |
| `ips[].average`、`ips[].accounts[].average` | IP 和账号七日均播，十进制字符串或 `null`。`published`、`recorded`、`sources` 提供分母、覆盖数和回填来源，`plan_ids` 指向成片明细 |
| `ips[].evaluated`、`ips[].breakouts`、`ips[].videos` | 爆款已判定数、命中数和成片判定。每条含七日播放值、基线样本数、中位数及三态 `is_breakout` |
| `ips[].daily` | 每个自然日的 `published` 和 `views` 环比，含前值、当日值、百分比、状态及两日成片 ID。状态包括 `comparable`、`increase`、`decrease`、`incomplete`、`no_baseline`、`zero_baseline` |
| `details` | 按授权排期 ID 索引标题和有效七日播放值，包括首个筛选日前一日成片供下钻。历史爆款基线只返回样本数和中位数 |

公式、观察窗口和缺值条件见 [决策记录](DECISIONS.md#14-看板指标开发试算)。

## 独立账号工作台

GET /api/v1/runtime 仅返回 mode（mock 或 account）和 environment。账号模式前缀为 /api/v1/workspace，不注册 Mock 路由或测试账号枚举。POST /auth/login 接受 username 和 password，返回 user、csrf_token，设置 8 小时 HttpOnly、SameSite Strict Cookie，预发布/生产强制 Secure。GET /auth/session 查询会话。写请求及 POST /auth/logout 需 X-CSRF-Token。连续 5 次密码错误暂停登录 5 分钟。POST /settings/users 新建账号必须有 password，PUT /settings/users/{id} 可重置密码，重置和权限变更都撤销会话。

IP、脚本、合规、排期、发布、看板、素材、用户、对标、选题和审计沿用工作台相对路径。独立模式对标导入仅接受 manual。GET /migration/feishu/sample 下载空模板。POST /migration/feishu/preflight 接受 draft-v1、source_table 与 records，返回逐行校验和 preview_hash。POST /migration/feishu/apply 提交同一批次和 preview_hash，重新校验。冲突行或未知 IP 导致整批拒绝，内容或 IP 映射变化须重新预检。详见 [演练指南](ACCOUNT-REHEARSAL.md)。

RC1 · 登记发布接受可选布尔 advertise，默认 false。详情 video.ad_request_id 表示是否创建投放占位。

二期 · /growth/campaigns GET 查询 start/end 闭区间、POST 创建计划。GET /growth/template 提供 Excel 模板，POST /growth/spend 上传原始 xlsx，写操作携带 CSRF。

二期 · /growth/leads GET 按 stage 和 page 列出，POST 登记来源，PUT /growth/leads/{id} 按 revision 更新跟进，POST /growth/leads/{id}/phone 授权查看号码。GET /growth/attribution 按 start、end、model=first 或 last 汇总。

## V2 演练 G03–G06

仅独立账号 development/testing。相对前缀 `/api/v1/workspace/growth`，所有非 GET 需会话和 X-CSRF-Token。日期闭区间最多 366 天。列表翻页从 1 起，每页 20 条，以 more 判断是否有下一页。金额为十进制字符串，成本分母零返回 null。

| 方法与路径 | 请求与响应 |
|---|---|
| GET /campaigns | start、end。成片目录增加 ip_id、ip_name、script_id、version_id、version_no。投放台账返回 can_edit、revision、status。纯客资角色只取可选来源。 |
| PUT /campaigns/{id} | area、budget、starts、ends、status（active/paused/ended）、expected_revision。返回新 revision，旧版本或日期排除历史消耗返回 409。 |
| POST /spend/preflight | 原始 xlsx，返回 preview_hash、ready、可用行 total、errors 数组（row、message），不写库。工作簿结构错误 422，超过 1 MB 返回 413。 |
| POST /spend | 同一文件，页面传 X-Preview-Hash 校验操作者、文件和计划版本，变化返回 409。兼容旧客户端直接上传，始终重验权限及所有行。冲突 409，数据错误 422，成功返回 created、batch_id。 |
| GET /spend | start、end，可选 campaign_id、batch_id、page。默认明细含计划、日期、指标及原行号；batches=true 按当前范围分批返回批次、时间、行数、计划数、消耗、表单与加权成本。旧记录归入无批次组。 |
| GET /leads、POST /leads/search | stage、valid 组合筛选。GET 支持 page，POST 用 JSON 的 phone 精确查找，不进 URL。结果仍脱敏。操盘手可见 staff 分配候选。 |
| PUT /leads/{id}/assignment | 仅操盘手，传 revision、assignee_id（null 取消），检查启用、客资角色和全部来源 IP，冲突 409。 |
| GET /leads/{id}/history | page，返回加密快照的授权展示字段，按修订倒序。查找、历史、跟进、号码查看遵循同一范围。 |
| GET /attribution | start、end、model=first/last，dimension=video（默认）/ip/account/campaign。每行以对应维度的 *_id 标识，无计划时 campaign_id 为 null。仅老板响应含 acquisition_cost。 |

投放读写和负责人范围见 [决策记录](DECISIONS.md)。导入审计 spend.import 关联 spend_batch；campaign.edit、lead.assign、lead.follow 和 lead.phone_view 可查元数据，不暴露 Excel 原文、手机号或跟进快照。

## V2 演练 G07–G09

仍使用上述工作台前缀、会话和 CSRF 规则。预检和确认分别验证账号及权限。

| 接口 | 数据合同 |
|---|---|
| GET /leads/template | 操盘手或客资人员下载单页 xlsx。表头为手机号、姓名、意向楼盘、意向工艺、来源类型、接触日期、计划名、来源记录号。楼盘与工艺可空，来源记录号使用文本。 |
| POST /leads/import/preflight | 原始 xlsx，1 至 500 行、最多 1 MB。返回 created 新客数、merged 新增到已有档案的触点数、skipped 重放行数、errors 行号与原因、preview_hash。预检不入账。 |
| POST /leads/import | 同一文件及必填 X-Preview-Hash。校验当前身份、文件、计划、客资修订及未处理来源集合。缺摘要或已变化返回 409，行错误返回 422，任一失败整批回滚。成功返回 created、merged、skipped。 |
| POST /leads/export/preview | 仅操盘手。JSON 传 ids 数组，1 至 20 个不同客资 UUID。返回 count 和 5 分钟一次性 ticket。 |
| POST /leads/export | 原 ids、ticket 与布尔 confirmed=true。重验权限、选集及修订，失效或重复使用返回 409。成功返回禁止缓存的 xlsx，仅含掩码手机号、阶段和有效性。 |
| GET /campaigns | 投放汇总增加 trend，按日返回 day、cost、forms、form_cost、alert。未录入日的四项指标为 null。可选 form_limit 为大于零、最多两位小数的元金额。未填或无表单时 alert 为 null。 |
| GET /attribution | 新增 funnel，contacts、valid、signed 对应同一批去重接触、当前有效和其中同期签约的人数。valid_percent、signed_percent 分别为有效率和有效到签约的百分数（两位小数字符串，零分母为 null）。 |
| GET /scripts/{id}/deals | 仅操盘手。model=first/last，page 从 1 起。跨版本核对全部签约，返回 items、more。每项含 title、version_no、video_id、plan、day、signed_on、lead_id，不返回客户资料、金额和成本。 |

## V2 演练 G10–G13

前缀仍为 `/api/v1/workspace/growth`。本批更改 Alpha 目录和归因列表的默认返回量，使用方须按翻页标志继续取数。所有页号从 1 起，每页最多 20 条。对每次请求重新计算当前授权范围。

| 接口 | 查询与响应 |
|---|---|
| GET /campaigns | 新增独立的 plan_page、video_page，plan_q 检索计划名，video_q 检索标题、IP、账号或成片编号。两个搜索词上限各 120 字，按字面匹配。pending=true 只取勾选投放且还没有计划的成片。返回 plan_page、video_page、plan_more、video_more。成片含 planned。 |
| GET /campaigns 的投放视图 | linked_videos 补足当前计划页引用而不在当前成片页的成片，daily 增加 handle。目录筛选不改变周期内授权范围的 total、daily 和 trend。纯客资账号不返回消耗或预算。 |
| GET /attribution | 新增 page、more 和分组 label。优先签约数、去重接触数、消耗降序，然后按维度 ID 升序。total 和 funnel 在分页之前计算，包含仅有线索或仅有消耗的分组。 |
| GET /leads 与 POST /leads/search | 工作台传 compact=true，返回 touch_count，不带 touches。为兼容旧客户端，省略时仍含触点数组。 |
| GET /leads/{id}/touches | 按 page 查看接触明细，按日期和同日录入顺序升序。返回 items 和 more，行含 day、source、video_id、label、campaign。仅有内容读取权限的老板或操盘手角色附带 script_id。移交后原负责人无权读取时返回 404。 |

离线密钥轮换和平台样例均无 HTTP 入口。外部字段和限制见 [映射表](DATA-MAPPING.md)，维护步骤见 [演练说明](GROWTH.md)。

## G14–G16 本机平台接入

仅在专用 testing SQLite 独立账号演练中，`GET /api/v1/runtime` 返回 `connections=true`。其余环境不注册以下路由。相对路径为 `/api/v1/workspace/growth/connections`。操盘手登录，POST 带 X-CSRF-Token。返回禁止缓存。

| 操作 | 约束及结果 |
| --- | --- |
| GET 根路径 | available 表示当前可发起只读尝试，平台权限仍待验证。script_id 为本库样例，logs 为本人最近 10 条计数及错误码。 |
| POST /demo | confirmed 必须为布尔真。一个事务生成固定离线样例，返回 script_id、notice 和 replayed。重复请求不再写业务数据。 |
| GET /{provider}/template | provider 为 feishu 或 douyin。返回带 UTF-8 BOM 的空 CSV 模板。 |
| POST /{provider}/preview | mode=file 默认，提交原始文件，飞书 table 参数默认 personal。mode=online 由服务端只读请求固定平台地址。返回 items、ready、blocked、more、ticket。预检无业务写入。 |
| POST /apply | 提交 confirmed 为真及 ticket。绑定当前会话，5 分钟内有效，进程重启失效。重新校验授权和整批预检摘要，变更或重放返回 409，成功返回 created。 |

上传 ≤1,000,000 字节，至多 100 条。文件过大 413，格式错误 422，授权参数不齐 409，平台读取失败 502。只返回本地错误摘要，不透传上游正文。目录、开关和试用步骤见 [个人试用](PERSONAL-TRIAL.md)。

## V2.0 Beta 1 · G17–G20

沿用独立工作台 /api/v1/workspace/growth，写请求必须带当前会话 X-CSRF-Token。非授权角色拒绝，预发布与生产不挂载。

| 路由 | 合同 |
| --- | --- |
| GET /leads 与 POST /leads/search | 可选 reminder 为 overdue、today、later、unset。返回 as_of、reminders 四类计数和 pending、行级 reminder。只统计当前授权且符合其他查询条件的在跟进客户。 |
| GET /campaigns | budget_pct 为 1–100 整数，默认 100。alerts_only 仅筛选目录。投放视图返回 budget_pct、budget_alerts 和计划的 lifetime_cost、remaining、budget_alert。纯客资人员无预算字段，禁止按预警筛选。 |
| GET /spend | 明细增加 revision，0 表示原始行。有效金额及数量取最新更正，保留原批次及行号。 |
| GET /spend/{id}/corrections | 沿用消耗可见范围，返回 original 和按修订倒序的 items，包含原因及时间。 |
| POST /spend/{id}/corrections | 仅操盘手。expected_revision、cost、impressions、clicks、forms、reason 及 confirmed=true。原因限定报表修订、录入错误、重复计费冲正。返回新 revision，冲突 409，未确认、值非法或无变化 422。 |
| GET /performance | 仅老板和操盘手。start、end、model（first 默认或 last）。返回 current、previous、对照日期与 people 业绩。仅老板另有 total、ips 和 funnel，含真实获客成本。 |
| POST /performance/preview | 仅老板，传 start、end、model。返回 ticket、ips 和 people 数量、deals 及 amount。 |
| POST /performance/export | 同一老板、范围及归因，带 ticket 和 confirmed=true。确认凭证有效 300 秒，绑定报表内容及账号，一次使用，失效或重放 409。返回三页 XLSX。生成与审计同事务。 |

所有金额按十进制计算，接口使用字符串，零分母返回 null。更正仅改演练统计，不触发外部支付、退款或广告写入。

## V2.0 Beta 2 · G21–G23

沿用 G14–G16 的路由前缀、操盘手登录及 CSRF 约束。provider 仅允许 feishu、douyin。GET 根路径新增 channels 和 health。每个平台提供 mode（startup、mock、oauth、off、expired）、remaining 秒数、busy、startup、oauth 及 available。health 含本人最近 24 小时失败数 failures、free_mb 和 low_disk。仅登录时的操盘手能查看本人接入日志。

| 请求 | 数据与约束 |
| --- | --- |
| POST /{provider}/authorize | simulate 必须是布尔值。返回 url。模拟始终走站内回调，网页授权仅允许同源试用启动器的固定回环地址。 |
| POST /{provider}/complete | state、code。取消时 code 传空串。一次性校验登录会话、平台与 5 分钟有效期，返回 mode。过期、重放、撤销为 409，拒绝为 422，换取授权失败为 502。 |
| POST /{provider}/disconnect | confirmed 为 true。禁用本次登录在该平台的读取，作废待回调状态和同步预检。不会在平台端撤权。 |
| POST /{provider}/preview | 新增 mode=mock，仅模拟连接允许。failure=none、once、always 控制失败注入，线上及文件只允许 none。返回 attempts。同步互斥冲突 409，暂时不可用重试耗尽 503。 |
| POST /wecom/events | confirmed 为 true，scenario 为 first、return、missing 或 conflict。只接受场景，不接收第三方原文。返回 result 为 created、merged 或 replayed。缺字段 422，来源冲突、未建立样例或样例号码占用 409。 |

预检限手动触发，一次请求同步执行，网络读取不持数据库事务。每次读取前及签发票据前复核权限和连接版本。每次写入复核会话、授权版本与批次摘要。文件不依赖平台授权。状态接口不会触发第三方调用。

## G25 定时预检

在 G21 前缀下新增 POST /{provider}/schedule。操盘手带 CSRF，正文传 confirmed 布尔真、当前 channels 中的 grant 版本、mode（mock、oauth 或 off）、minutes（5 或 15，默认 5）。返回 active。只有与当前连接匹配的模式可开启。重复启动、授权变更、使用启动凭据均拒绝，返回 409。off 只停止任务，保留连接。暂停后可重新开启。

GET 根路径的 channels 各自新增 grant 和 schedule。grant 为连接版本标识，不可用于平台鉴权。schedule 为空表示关闭，否则含 minutes、next_seconds、paused 和最近 result。成功摘要含 total、count、attempts、more、blocked，失败给出 code。后台不签发写入票据。

## V3 A01 · 独立演练

仅 runtime.ai_preview 为真时注册。前缀 `/api/v1/workspace/topics`，全部 POST 需登录与 CSRF。

| 路径 | 合同 |
| --- | --- |
| /assistant-demo | 操盘手显式提交 confirmed=true，在演练 IP 1 下创建一套合成样例，重复返回相同选题 id |
| /{topic_id}/suggestion | 服务端加载选题与对应 IP，复核写权限、状态与来源。返回 title、fields、通用词库版本 word_version、matches、outcome。已有脚本返回 current 且 ticket 为空，否则返回 5 分钟票据 |
| /{topic_id}/suggestion/accept | 仅接收 ticket 和 confirmed=true。返回 id 与 created。并发重复操作仅首个创建。当前脚本已存在时不更新。提交审核仍走原 transitions |

票据绑定会话、选题、IP、语气、状态、模板和词库版本。过期、篡改、来源或词库变更返回 409，缺确认 422。适配器限流 429，超时或无效响应 502。无权限返回 403 或 404。预览无脚本写入，审计不记录原文或票据。

## V3.0 Alpha 1 · A02 逐处改写

仅独立试用库显式启用 --ai-preview 时提供。以下路径相对 /api/v1/workspace/scripts/{script_id}/rewrite。要求脚本写入权限与 IP 授权，POST 还需 CSRF。

- POST /preview 接受 expected_revision、check_id、index（命中序号，从零开始）及 occurrence（字段内不重叠出现序号，从零开始，默认 0）。返回规则分类、风险、词库版本、范围、解释、示例、总次数、原片段和前后各至多 38 个字符。无脚本写入。
- POST /apply 在上述参数上增加 confirmed=true 和 replacement（单行 1–160 字）。服务端重算位置，成功返回复检后的脚本详情。修订、状态、词库冲突或字符边界不明确返回 409，无效选择或替换返回 422。
- GET /history 按时间倒序返回 items，最多 20 条成功采纳和改写摘要，不返回正文或替换文字。

## V3.0 Alpha 1 · A03 获权文稿拆解

POST /api/v1/workspace/benchmark/videos/{video_id}/transcript 只在独立 --ai-preview 试用库注册。需要会话、CSRF、可写目标 IP 与存在的视频。JSON 仅接受 target_ip_id、authorized（布尔真）与 text（1–12000 字符，每句至多 800 字符）。空白、疑似手机号和未确认授权返回 422。返回 version、count、cards 与 fields。每项卡片包含 key、label、tag、number（从 1 开始的句序）和 quote（原文子串）。无匹配时后三项为 null。人工核对后沿用原 analyses、topics 接口保存。

## V3 选题池离线复盘与推荐

仅独立试用库启用 --ai-preview 时注册，POST 需要会话、CSRF 与可写 IP。路径前缀为 /api/v1/workspace/topics/discovery/{ip_id}。两次请求均传 end=YYYY-MM-DD（北京时间，2000 年至今天）。

- POST 前缀路径返回 report（起止日期、最少样本、倍数、逐片判定、缺口、结构频次）、has_sources 和 ideas（标题、说明、原因、拆解 ID、对标视频 ID、建议 key）。没有数据时返回空列表。
- POST 前缀路径加 /accept，仅接受 key 和 confirmed=true。重算当前候选，检查会话、人设、IP、截止日和建议内容。成功只返回新待写选题的 id。重复、失效或来源不再匹配返回 409，字段非法或未确认返回 422，撤权按现有 IP 规则返回 403 或 404。

## V3 A06–A08 · 模拟脚本建议

前缀为 `/api/v1/workspace`。仅独立试用库启用 --ai-preview 时开放。写入需要 CSRF，所有模型操作都要校验会话与目标 IP 写权限。

| 方法和路径 | 合同 |
| --- | --- |
| GET /topics | 启用助手时附 model_ips，只列当前账号已启用模拟且可写的 IP |
| GET /topics/model/{ip_id} | user_id 缺省取本人。操盘手可选该 IP 的启用写账号，编导仅本人。返回 users、user_id、day、reserve_fen、policy、usage 和跨日期最近 20 条 recent，含当前选题标题、调用状态、拒绝原因或错误码、模拟用量及关联脚本状态和修订号 |
| PUT /topics/model/{ip_id}/{user_id} | 仅操盘手。enabled 布尔值，daily_calls 为 0–1000 整数，budget_fen 为 0–100000 整数，revision 首次为 0，更新必须与现值匹配。成功返回递增版本，冲突 409 |
| POST /topics/{topic_id}/suggestion | mode 默认 offline。simulation 需额外授权和预留额度。返回原建议结构及 adapter、cost_fen 和 usage（离线时为空）。429 表示次数、预算或限流，502 表示响应失败，504 表示模拟超时。前端保留手动离线入口 |
| POST /topics/{topic_id}/suggestion/reject | 仅模拟建议，提交原 ticket、confirmed=true 及 reason（facts、style 或 risk）。成功返回 rejected，不建稿，不再允许采纳该票据 |
| POST /topics/{topic_id}/suggestion/accept | 沿用 ticket 与 confirmed=true，模型建议额外检查策略、归属及记录状态。已有脚本只返回原 ID，禁止覆盖、重复建稿或自动审批 |

采纳后可从原脚本改写历史接口核对 adapter。未采纳预览仅保存摘要，无法通过历史接口重新获取票据或内容。

## A09–A13 与 G27

以下接口位于 /api/v1/workspace，仅隔离试用开放，写请求需 CSRF。路径前缀为 /topics/model/{ip_id}/studio。

| 方法与后缀 | 授权与结果 |
| --- | --- |
| GET 根路径 | 需目标 IP 写权限。返回 active、history、plan 和 prompt，初始 revision 为 0 |
| POST /evaluate | 需目标 IP 写权限。试算四种场景，返回 prompt 和 results，每项包含 scene、sample 和 quality，不存草稿 |
| PUT /publish | 操盘手提交设置和当前 revision，返回新 revision，过期返回 409 |

设置字段为 model（local、gpt-4.1-mini、gpt-4.1）、timeout（1–8 秒）、opening（跟随人设、问题切入、先看结果）、focus（跟随人设、验收细节、空间动线、预算核对）、ending（现场核对、收藏清单、留言互动）。拒绝未知字段。选题建议返回 template、model、prompt、quality。quality 包含通过数 passed 和带 label、passed、detail 的 items。原模拟授权与人工确认继续生效。

平台连接的渠道新增 saved，在当前登录没有活动任务但存在旧计划时返回上次模式、间隔及摘要。schedule 返回 next_seconds，暂停时为空。停止操作同时移除已保存计划。重新授权会清除旧计划。
