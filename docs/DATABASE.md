# P0 数据库设计

当前独立账号接口、数据切换与验证步骤见 [独立账号演练](ACCOUNT-REHEARSAL.md)。下文早期开发记录保留用于追踪。

以下为完整 P0 逻辑模型。首个 Alembic revision `20261210_p0_data` 已实现开发数据、Mock 导入及人工发布依赖的 24 张表；此表结构可用于前期开发，未列入 revision 的字段、索引和服务以各任务验收推进。MySQL 8 使用 InnoDB、`utf8mb4`、UTC `DATETIME(6)`；API 按 RFC 3339 交换时间，按约定业务时区处理日历与统计。业务 ID 由应用生成 UUID，存为 ASCII `CHAR(36)`；平台标识按原字符串区分大小写。下表 `?` 表示可空，`UQ` 表示唯一约束，`FK` 为数据库外键。业务实体共有 `id`、`created_at` 和 `updated_at`，不可变快照与事件仅需创建时间。

## ER 图

```mermaid
erDiagram
    user_account ||--o{ user_session : opens
    user_account ||--o{ user_role : has
    role ||--o{ user_role : grants
    user_account ||--o{ user_ip_grant : has
    ip_account ||--o{ user_ip_grant : scopes
    ip_account ||--o{ platform_account : binds
    ip_account ||--o{ script : owns
    script ||--o{ script_version : submits
    script ||--o{ script_review : records
    script_version ||--o{ script_review : targets
    script ||--o{ script_material : drafts
    script_version ||--o{ version_material : snapshots
    material ||--o{ script_material : referenced
    material ||--o{ version_material : retained
    ip_account ||--o{ material : authorizes
    material ||--o| material_upload : uploads
    material ||--o{ material_tag_link : labels
    material_tag ||--o{ material_tag_link : labels
    word_set ||--o{ forbidden_word : contains
    word_set ||--o{ compliance_check : evaluates
    script ||--o{ compliance_check : scanned
    benchmark_account ||--o{ benchmark_video : publishes
    benchmark_video ||--o{ benchmark_analysis : analyzed
    ip_account o|--o{ benchmark_analysis : targets
    benchmark_analysis ||--o{ topic : inspires
    topic o|--o{ script : inspires
    ip_account ||--o{ publish_plan : schedules
    script_version ||--o{ publish_plan : pins
    publish_plan ||--o| published_video : registers
    published_video ||--o{ video_metric_snapshot : observes
    import_batch ||--o{ import_row : tracks
    user_account o|--o{ audit_log : operates
```

`external_ref` 对接多类内部对象，由应用在同一事务验证资源类型与存在性。图中省略创建人、配置项、外部标识和审计目标的通用关系。投放、消耗、线索、成交表进入后续阶段设计，预期均通过内部成片 ID 接续。

## 数据字典

| 表 | 核心字段、类型与约束 |
| --- | --- |
| `user_account` | `username VARCHAR(80) UQ`，`password_hash VARCHAR(255)?`（仅外部绑定者可空），`display_name VARCHAR(100)`，`enabled BOOL`；停用立即撤销会话。 |
| `user_session` | `token_hash BINARY(32) UQ`、`user_id FK`、`expires_at DATETIME(6)`、`revoked_at?`。保存散列，按用户与到期时间索引。 |
| `role` | `code VARCHAR(40) UQ`、`name VARCHAR(80)`、`enabled BOOL`。动作权限采用服务端受控角色表；D11 确认一期可配置细度。 |
| `user_role` / `user_ip_grant` | `(user_id, role_id)` 和 `(user_id, ip_id)` 各为复合主键及 FKs。 |
| `ip_account` | `canonical_name VARCHAR(100) UQ`、`positioning/voice/audience TEXT`、`avoid_topics/must_topics JSON`、`owner_id FK?`、`status VARCHAR(20)`（active, paused, incubating）、`weekly_minimum SMALLINT UNSIGNED?`、`revision INT`。 |
| `platform_account` | `ip_id FK`、`platform VARCHAR(24)`、`handle VARCHAR(150)?`、`display_name VARCHAR(120)?`、`active BOOL`。账号平台键由 external_ref 绑定；凭据不入该表。 |
| `script` | `ip_id FK`、`topic_id FK?`、`title VARCHAR(255)`、`draft_content JSON`、`status VARCHAR(24)`、`current_version_no INT?`、`revision INT`、`created_by FK`；索引 `(ip_id,status,updated_at,id)`。 |
| `script_version` | `script_id FK`、`version_no INT`、`title VARCHAR(255)`、`content JSON`、`submitted_by FK`、`submitted_at`、`compliance_check_id FK`；UQ `(script_id,version_no)`，发布和审核使用不可变记录。 |
| `script_review` | `script_id FK`、`version_id FK`、`actor_id FK`、`from_status/to_status VARCHAR(24)`、`action VARCHAR(24)`、`reason TEXT?`、`created_at`。版本必须属于该脚本。 |
| `material` | `ip_id FK`、`kind VARCHAR(16)`（video, image, cover）、`provider VARCHAR(24)`、`bucket VARCHAR(128)`、`object_key VARCHAR(512)`、`object_version VARCHAR(128)?`、`filename VARCHAR(255)`、`mime VARCHAR(100)`、`bytes BIGINT UNSIGNED`、`duration_ms INT UNSIGNED?`、`width/height INT UNSIGNED?`、`thumbnail_key VARCHAR(512)?`、`processing_state VARCHAR(20)`、`archived_at?`。UQ `(provider,bucket,object_key)`。 |
| `material_upload` | `material_id FK UQ`、`actor_id FK`、`multipart_id VARCHAR(512)`、`expected_bytes BIGINT UNSIGNED`、`expires_at`、`status VARCHAR(16)`；临时上传记录受同一 IP 授权，存储只在完成后可引用。 |
| `material_tag` / `material_tag_link` | 标签 `dimension VARCHAR(24)` + `name VARCHAR(100)` UQ；关联 `(material_id,tag_id)` 复合主键，两端 FK，标签反查索引。授权 IP 取素材归属，不从标签推导。 |
| `script_material` / `version_material` | `(script_id,material_id)` 与 `(version_id,material_id)` 各为复合主键，`usage_position VARCHAR(120)?`；素材 FK 限制删除。前者是草稿引用，后者是提交时不可变引用。引用次数按关联脚本去重计算（草稿与历史版本同脚本计一次）。 |
| `word_set` / `forbidden_word` | `word_set` 含 `version_no INT UQ`、`created_by FK`；词项 `word_set_id FK`、`term/normalized_term VARCHAR(160)`、`category VARCHAR(24)`、`risk VARCHAR(12)`、`platform_scope VARCHAR(16)`，UQ `(word_set_id,normalized_term,platform_scope)`。词库变更创建新版本。 |
| `compliance_check` | `script_id FK`、`word_set_id FK`、`actor_id FK`、`scope VARCHAR(16)`、`content_hash BINARY(32)`、`result JSON`、`outcome VARCHAR(16)`、`medium_reason TEXT?`、`created_at`。结果保留字段路径、匹配位置、严重度与词条标识。 |
| `benchmark_account` | `platform VARCHAR(24)`、`name VARCHAR(150)`、`follower_count BIGINT UNSIGNED?`、`direction/notes TEXT?`、`maintainer_id FK`。 |
| `benchmark_video` | `account_id FK`、`url VARCHAR(2048)`、`views/likes/comments BIGINT UNSIGNED?`、`collected_at`、`source VARCHAR(20)`（manual, import, integration），平台稳定标识走映射。 |
| `benchmark_analysis` | `video_id FK`、`hook_type VARCHAR(80)`、`structure JSON`、`tempo/conversion_action/conclusion TEXT`、`target_ip_id FK?`、`author_id FK`。 |
| `topic` | `analysis_id FK`、`title VARCHAR(255)`、`description TEXT?`、`status VARCHAR(16)`（pending, scheduled, discarded）、`target_ip_id FK?`。 |
| `publish_plan` | `ip_id FK`、`version_id FK`、`scheduled_at`、`status VARCHAR(16)`、`revision INT`；索引 `(ip_id,scheduled_at,id)`。归属 IP 须与该版本脚本一致。 |
| `published_video` | `plan_id FK UQ`、`platform_account_id FK`、`published_at`、`url VARCHAR(2048)`、`registered_by FK`、`source VARCHAR(16)`；内部 `id` 与平台视频 ID 分开。投放意向列待 D01 确认。 |
| `video_metric_snapshot` | `video_id FK`、`milestone TINYINT UNSIGNED`（1/3/7）、`observed_at`、`views/likes/comments BIGINT UNSIGNED?`、`completion_rate DECIMAL(6,5)?`（0 到 1）、`source VARCHAR(16)`、`recorded_by FK`；UQ `(video_id,milestone)`。更正留审计。 |
| `external_ref` | `provider VARCHAR(24)`、`namespace VARCHAR(128)`（例如飞书表或抖音账号命名空间）、`object_type VARCHAR(24)`、`external_id VARCHAR(191)`、`internal_id CHAR(36)`；UQ `(provider,namespace,object_type,external_id)`；索引 `(object_type,internal_id)`；字符串用区分大小写的校对规则。 |
| `import_batch` / `import_row` | 批次 `source VARCHAR(24)`、`file_hash BINARY(32)`、`mapping_version VARCHAR(40)`、`status VARCHAR(20)`、`actor_id FK`、`counts JSON`。行 `batch_id FK`、`row_no INT`、`source_key VARCHAR(191)`、`status VARCHAR(20)`、`internal_id CHAR(36)?`、`errors JSON?`；UQ `(batch_id,row_no)`；目标幂等依赖外部映射。 |
| `system_setting` | `key VARCHAR(100) UQ`、`value JSON`、`updated_by FK`、`revision INT`；仅存允许修改的业务设置，例如经确认的统计时区。 |
| `audit_log` | `occurred_at`、`actor_id FK?`（系统事件可空）、`ip_id FK?`、`object_type VARCHAR(32)`、`object_id CHAR(36)?`、`action VARCHAR(64)`、`outcome VARCHAR(16)`、`before_json/after_json JSON?`、`reason TEXT?`、`request_id VARCHAR(64)`。按时间、对象、IP 索引；只追加，凭据与敏感内容脱敏。 |

## 模板 JSON 结构

`draft_content` 与版本 `content` 共享 [11 字段契约](PRD-P0.md#标准脚本字段)。主体、开头、中段、结尾、内容提供方、施工阶段与封面标题用字符串；`compliance_checklist` 用人工核查条目数组，`platform_copy` 用 `douyin/xiaohongshu/wechat_moments` 字符串对象，`alternative_titles` 用同键名的字符串数组对象，`video_tag_references` 用字符串数组。存储前由 Pydantic 校验形状。飞书旧字段按版本映射，无法转换的行进入错误报告。

## 完整性与删除

跨表归属由数据库 FK 与服务事务共同校验。每个已提交版本包含提交时的素材引用，现有草稿改动不能改变历史。记录归档优先，限制删除有依赖的版本、IP、成片与素材。对象、日志和派生资源按确认的保留策略处理。看板使用索引完成限定窗口查询，数据量超出验证负载再评估汇总表。


## 开发数据的实现边界

`seed_dataset` 保存版本标识，Mock HTTP 事务持共享锁，初始化和重置持写锁。开发数据表的 `seed_namespace` 为空时属于独立数据，重置不会匹配该记录；若未标记记录仍通过 FK 引用种子数据，数据库阻止相关删除且整批回滚。测试素材的 `provider=fixture`，只有三条记录关联二进制文件。可靠的历史审计、完整角色权限与生产表优化随业务任务完成。

`external_ref.payload_hash` 用于导入与人工发布的相同内容重试。Mock 竞品、手工输入与基准种子来源命名空间独立。人工发布写入内部成片 ID、抖音外部 ID、排期与脚本状态和审计日志，作为同一事务提交。


`20261210_workspace` 增加开发工作台的 `mock_workspace_session`。记录关联的测试用户、Cookie 指纹、CSRF token 和失效时间，受 `seed_namespace` 清理约束。退出后会话删除。本轮 IP 档案表和历史脚本/成片表由服务按数据权限关联统计。

`20261210_script_compliance` 新增 `script_compliance_check`，保存脚本、草稿修订、操作者、词库、范围、命中与中风险说明。提交成功的检测记录关联到对应不可变脚本版本。历史测试版本保留原数据；旧版本无新检测记录时不反补虚构结果。


开发迁移 `20261211_material_tags` 增加 `material_tag_link(material_id,label)` 组合主键和标签查询索引。当前为素材级文本标签，使用 NFKC、去空白和大小写归一，分类维度及标签主表保留原设计。私有本地存储使用内部素材 ID 作为目录键，存放原件、JPEG 缩略图；夹具用 `fixture` 来源。版本关联复用 `version_material`，草稿改动不修改旧版本关联。


迁移 `20261212_material_multipart` 增加 `material.archived_at`、`material_upload`。上传表保存操作者、IP、类型、文件指纹、大小、分片 SHA-256、MinIO Upload ID、状态和有效期，`(actor_id,ip_id,kind,fingerprint)` 唯一。任务 ID 在合并通过后复用为素材 ID。对象键为 `materials/{id}/original` 与 `materials/{id}/thumbnail.jpg`。归档只是数据库状态，保留对象以支持恢复。

## 模拟工作流的数据关联

- `benchmark_analysis.video_id` 指向对标视频，`topic.analysis_id` 指向拆解。`topic.target_ip_id` 沿用拆解目标 IP，新增 `script.topic_id` 引用沿用同一 IP。选题状态表示人工维护的选题进度。
- `word_set.version_no` 最大值为当前版本。发布和恢复插入新的 `word_set` 及其完整 `forbidden_word` 集合，已有 `script_compliance_check.word_set_id` 始终指向原快照。删除通过新版省略对应词条完成。停用词条保存在快照中，自动扫描只载入启用词条。
- 审计查询仅展示时间、操作者、操作、对象和结果。词库版本操作记录版本和词条数量，报告校验错误只带字段位置和错误码。

测试账号管理复用 `user_account`、`user_role` 和 `user_ip_grant`。更新用当前公开账号配置的摘要作为并发校验值。权限与启停变更在同一事务内替换关联、删除该用户的 `mock_workspace_session` 并写入脱敏审计。此变更复用现有表结构。

## 20261214_accounts

user_account 新增 failed_attempts 与 blocked_until。独立密码使用随机盐和 scrypt，哈希写入原 password_hash。新增 user_session，关联 user_id，保存 token_hash、csrf_token、expires_at 和通用元数据。账号角色变更与会话撤销同事务。mock_workspace_session 保留供测试。换绑保留 platform_account 原记录，published_video.platform_account_id 不变。导入沿用 external_ref 唯一约束。

RC1 · advertising_request 以 video_id 唯一关联成片，requested_by 指向操作账号。

二期 · ad_campaign 计划名唯一，按 video_id 关联成片。campaign_spend 按计划和日唯一。金额用定点小数。

二期 · sales_lead 使用带密钥的手机号摘要唯一去重，客户信息加密，阶段和签约日期支持统计。lead_touch 按 lead_id 和 sequence 唯一，保存接触日期、来源、成片与可选计划。

## 20261215_growth_ledger（V2 独立库）

上接 20261215_leads。以下关联均复用内部 ID，时间为 UTC。升级前保留独立备份，禁止对 V1 库运行。降级会丢失批次、负责人和跟进历史等新增信息。

| 结构 | 约束与迁移行为 |
|---|---|
| ad_campaign | revision 从 1 起，status 默认 active。可编辑 area、budget、starts、ends、status。名称仍唯一。 |
| spend_batch | 每个成功批次保存 actor_id、file_hash（SHA-256）、created_at。无原始文件、文件名或单元格副本。 |
| campaign_spend | batch_id 外键、row_no 为 Excel 行号，组合唯一。升级前两列均为空。保留计划与日期唯一约束。 |
| sales_lead | assignee_id 可空，关联 user_account，新增负责人、创建时间与 ID 联合索引。signed_revision 为签约可参与归因的最大触点序号，旧签约取升级时 revision。 |
| lead_follow | lead_id、revision 组合唯一，actor_id 为登录账号，details 用同库 Fernet 加密保存本次跟进快照。仅追加，旧客资不虚构历史。 |

## G07–G09 离线导入与审计

本批未改表，迁移头仍为 20261215_growth_ledger。每个新增接触与 external_ref 同一事务提交。provider 为 lead_xlsx，namespace 为 offline-v1，object_type 为 lead_touch，internal_id 指向触点主键。external_id 与 payload_hash 分别为来源号和规范化行内容的带密钥摘要，使用不同前缀。保留唯一约束，避免文件改名、重新排序或并发写入形成重复触点。不存工作簿、原始行或明文事件号。演练密钥需随库独立备份，轮换须同时处理手机号和导入映射。若未来不能重建来源摘要，需保留旧索引密钥或重新核对来源。

lead.import 只记录统计数，单条接触沿用 lead.touch。lead.export_masked 使用服务端签发的一次性随机事件 ID 作为审计主键。生成工作簿前先在同一事务写审计，重用该确认会触发主键冲突。审计含操作者、时间、数量、脱敏标识及内部客资 ID，不保存确认票据、姓名、电话和文件。记录的是服务端生成结果，不能证明浏览器已保存。

## 20261216_lead_rotation · V2 隔离库

- `ix_touch_history(lead_id, day, sequence)` 支持按客户和接触顺序分页。客资列表简版只统计当前页的触点数量。
- `lead_key_rotation` 为库级维护记录。generation 是递增整数主键，profiles 和 followups 记录本次重写的档案及跟进条数，created_at 记入库时间。仅最新代的 wrapped_index 保存由新 Fernet 密钥加密的 32 字节查重密钥，旧代清空该列。数据库不存明文主密钥。
- 无轮换记录时兼容从原密钥派生索引。发生轮换后读取最新代，解密失败或首条电话摘要不匹配则拒绝访问。索引仍用于手机号、来源号和源行摘要，保持历史导入可重放。仅轮换加密密钥不能解决索引密钥泄露。
- 业务密文重写、代次登记和会话撤销共用事务。Mock 只处理带 seed_namespace 的表，维护记录不参与样本重置。已轮换的库拒绝直接降级，离线生成降级 SQL 也会拒绝。回退须同时恢复轮换前备份与其配套密钥。

## G14–G16 接入演练

无新迁移。仅独立 SQLite。飞书沿用 external_ref 的 table- 加表标识 SHA-256 和记录 ID 去重。抖音按原账号与作品外部键匹配，video_metric_snapshot.source 标出 trial_file 或 trial_online。合成成片及播放来源为 mock。离线流程用 trial/chain-v1/script/home-tour 保存完成标记。新建的样例 IP、脚本、成片、投放、消耗、客资、触点和标记同事务提交。失败时单独记录 trial 错误码。

预检内容由进程临时密钥加密并校验完整性，凭证仅在浏览器内存中短暂停留。数据库不保存平台凭据、原始文件或预检凭证。个人脚本及指标确认后在演练库中保存，目录须由本人管理。不得同步至生产。

## 20261217_growth_beta · V2 Beta 1

- sales_lead.due_at 是可查询的 UTC 秒级到期时间，按 (due_at, id) 索引。原 next_at 仍在加密档案与跟进快照中。reminder_pending 标记待重建的历史记录。迁移不读取密钥。升级后本地演练启动器或独立库命令 `python -m app.index_reminders` 在受控进程中分批读取旧密文，失败回滚。不得将新索引字段视为加密字段。
- 首次签约将 signing_owner 写入加密档案，值为当时负责人账号 ID 或 null。缺字段表示历史未记录。移交不改，退出签约清除。密钥轮换整体重封装该档案，不持久化明文成交金额或销售业绩副本。
- spend_correction 使用 spend_id、actor_id 外键以及唯一 (spend_id, revision)，每次追加一份完整指标和枚举原因。原 campaign_spend 不变，行修订从 1 递增。写入锁定原行，检查当前修订，同事务记录 spend.correct。读取使用 effective_spend.current 的统一投影。已有更正时拒绝删除该表回退。
- growth.export 审计主键为服务端签发的一次性 UUID。只记录账号、时间、日期范围和归因方式，报表内容和票据不写入审计。

## V2.0 Beta 2 · G21–G24

数据库仍为 20261217_growth_beta。无新表或 MySQL 迁移。接入任务复用 audit 的 trial 记录，按操盘手查看最近 10 条及近 24 小时失败计数。仅记录动作、计数、结果类别、尝试次数与错误码。授权码、令牌与回调状态均不入库。试用包只运行单进程，用户授权存进程内存，凭据不随升级迁移。

企微模拟按企业和事件 ID 摘要登记 external_ref（trial / wecom / lead_touch）。同一事件的映射计划、来源、日期和合成外部联系人摘要冲突时拒绝覆盖。号码查重、加密和触点新增由原业务事务完成。停机升级复制库文件、客资密钥和 private，复核 user_account、script、material、sales_lead、lead_touch、ad_campaign、campaign_spend 数量。只清理副本 user_session。

## G25–G26 收尾

无表结构变更。新增 trial.{provider}.schedule 和 trial.{provider}.scheduled 审计动作。会话任务不持久化，数据库只保留操作和预检摘要。停服恢复核验增加 lead_follow 数量与逐条解密。--verify-backup 与 --upgrade-from 互斥，前者仅在临时副本执行相同恢复流程。

## A01

无新增表、无迁移，V3 个人试用目录默认为 data/v3-personal-trial。样例复用 external_ref 的 trial / assistant-v1 / topic 映射，选题、拆解与脚本仍沿用原表。预览使用进程临时 Fernet 密钥保护票据，重启失效。审计动作 assistant.preview、assistant.accept 记录模板版本、内部对象、结果或错误码。采纳在同一事务创建草稿、关联选题并记录通用词库检查。

## V3.0 Alpha 1 · A02 逐处改写

无新表或迁移。脚本修订、同范围 compliance_check 与 assistant.rewrite 审计在同一事务内提交。明文脚本仍按原机制保存。助手审计仅记字段、分类、风险、词库版本、范围、修订、检测结论与剩余命中项数。历史读取按命名空间、IP 与脚本过滤，兼容旧 assistant.accept 条目缺少复检摘要。

## V3.0 Alpha 1 · A03 获权文稿拆解

不新增表或迁移。预览仅写 assistant.transcript 审计，关联视频和目标 IP，摘要只含规则版本和句数。确认填入仅修改浏览器表单，单独保存再写 benchmark_analysis。原文和引用不自动写入拆解、审计或选题，手工写入字段的内容仍按原流程保存。

## V3 A04、A05

无需迁移。读取已发布排期、原发布账号、七日快照和排期关联的脚本版本，预览不写入选题。确认写入 topic，保留 analysis_id、target_ip_id 和 pending 状态。复用 topic.create 审计，新增 assistant.discovery（版本、命中与推荐数）及 assistant.recommend（版本、拆解 ID），审计摘要不含正文、标题、人设或建议 key。

## V3 A06–A08 · 迁移 20261218_model_usage

- model_policy 以 user_id、ip_id 唯一关联账号及 IP。enabled 控制模拟调用，daily_calls 与 budget_fen 为每日次数及模拟金额上限，revision 用于并发更新与预览失效。无记录默认关闭。
- model_call 按 policy_id、day 建索引，day 按北京时间的调用发起日归属。topic_id 指向选题，script_id 仅采纳时写入。adapter 记录版本，input_tokens、output_tokens、cost_fen 为演练值。reserved 先占用 5 分，结算为 preview 或 comparison，异常为 failed，返回时权限或来源改变为 invalidated。preview 可进入 accepted 或 rejected。reason 仅存枚举或错误码。
- 审计记录 assistant.policy、assistant.reserve、assistant.settle、assistant.review 及原预览和采纳摘要。上述两张表和审计不保存原始提示、凭据、脚本正文或上游响应。采纳后的脚本沿用原业务表。
- 演练升级支持 20261216_lead_rotation、20261217_growth_beta 和本次版本，升级前后核对两张表行数，旧版本按零行处理。已有授权数据或无法检查时拒绝降级，须保留升级前完整备份。

## 20261219_studio

由 20261218_model_usage 升级。studio_revision 以 ip_id、revision 唯一，actor_id 记录发布人，settings 只存模型标识、超时与提示词选项。preflight_task 以 user_id、provider 唯一，保存 session_id 引用、模式、间隔、到期、下次时间、暂停、结果摘要和 90 秒执行租约。会话引用不存登录令牌，不设强外键以保留登出后的计划摘要。过期或无会话时无法自动执行。不持久化平台凭据、样本或原始响应。

两表非空时拒绝直接降级。复制升级比对两表计数并清空登录，恢复后需重新授权。生产迁移工具见[部署与监控](DEPLOYMENT.md)。
