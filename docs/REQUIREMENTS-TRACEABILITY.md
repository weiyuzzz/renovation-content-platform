# P0 需求追踪与验收证据

核验日期：2026-12-10（America/Denver）。依据为 V1.0 原文 §2、§4–§10，以及 [P0 基线](PRD-P0.md)、[任务](TASKS.md)、[验收](ACCEPTANCE.md)、[进度](PROGRESS.md) 和 [甲方待确认项](QUESTIONS.md)。R/N 编号来自仓库 P0 基线，原文按章节定位。投放消耗、线索归因和 AI 保留在后续期。

## 当前集成分支

#10、#11、#18、#20 的改动已在本分支整合。#19、#21、#22、#23 已在基础提交 d2e4279 中。R01–R11 现有独立账号路径见 [演练指南](ACCOUNT-REHEARSAL.md) 和 [自动化用例](../backend/tests/test_account_workspace.py)。下方为原提交历史证据，原分支状态不代表当前验收结论。

## 快照与证据

| 代号 | 版本与位置 | 已有证据 |
| --- | --- | --- |
| M | [main 基线 04b9651](https://github.com/weiyuzzz/renovation-content-platform/commit/04b96516837e73fa1897711411d6877f0376c76c) | [项目进度](PROGRESS.md)与[验收记录](ACCEPTANCE.md)记录开发工作台、素材、排期、播放和基础看板验证。后端用例见 [test_p0_data.py](../backend/tests/test_p0_data.py) 与 [test_health.py](../backend/tests/test_health.py)。 |
| W | [PR #10，dbf726d](https://github.com/weiyuzzz/renovation-content-platform/pull/10/files)，待合入 main | PR 记录 28 项后端用例、前端构建及 HTTP 冒烟通过。验证模拟对标、词库、飞书预检和审计检索。 |
| U | [PR #11，42b2e98](https://github.com/weiyuzzz/renovation-content-platform/pull/11/files)，基于 W，待合入 main | PR 记录本机 31 项后端用例。[Actions 48639399013](https://github.com/weiyuzzz/renovation-content-platform/actions/runs/48639399013) 的 workspace 与 compose-recovery 均通过，含 Chromium、MySQL 和 MinIO 隔离恢复。 |
| D | [PR #18，74c9183](https://github.com/weiyuzzz/renovation-content-platform/pull/18/files)，独立基于 M，待合入 main | PR 记录 26 项后端用例、前端构建、HTTP 冒烟，以及 1440 px 和 390 px Chromium。验证看板试算，运行数据来自隔离 SQLite。 |

状态用语为「未开始」「开发中」「Mock 已验证」「真实组件已验证」「甲方待确认」「正式验收通过」。真实组件验证指使用实际浏览器、数据库或对象存储执行测试。正式验收须记录目标环境、授权样本和甲方结论。截至快照日尚无正式验收证据。PR 分支上的证据按相应提交阅读。

已记录的复现入口包括 `cd backend && python -m pytest -q`、`cd frontend && npm run build`、`node scripts/smoke.mjs`。U 的 CI 另运行 `node frontend/tests/workspace.mjs` 与 `bash scripts/rehearse-compose-recovery.sh`。本矩阵引用这些历史结果。

## 功能追踪

下表的工作台路由相对 `/api/v1/mock/workspace`，适配路由明确使用 `/api/v1/mock`。表结构见 [表定义](../backend/app/persistence/tables.py)、[数据字典](DATABASE.md) 与 [迁移](../backend/migrations/versions)。主线已合入的代码路径使用相对链接，待合入部分使用上表 PR 文件链接。

| 需求与原文 | 任务／验收 | 实现、接口、主要数据 | 证据与剩余条件 |
| --- | --- | --- | --- |
| R01 登录、角色和 IP 授权（§4.10、§6、§10） | T01、T02；A03、A13 | M [mock_workspace.py](../backend/app/api/mock_workspace.py)、[LoginPage.vue](../frontend/src/components/LoginPage.vue)，`/accounts`、`/auth/login`、`/auth/session`、`/auth/logout`；用户、角色、授权、开发会话表。U 增加 `users.py`、`UserDirectory.vue`、`/settings/users`。 | Mock 已验证。M `test_workspace_session_csrf_scope_and_ip_audit`，U 验证撤销会话、权限及审计。正式凭据、登录源、自审和角色矩阵待甲方 Q09（[#2](https://github.com/weiyuzzz/renovation-content-platform/issues/2)），正式业务入口依赖 #12。 |
| R02 IP 档案、风格卡、绑定、启停、产出（§2、§4.2、§11） | T03、T09、T11；A04、A09、A10 | M `mock_workspace.py`、[ProfileDirectory.vue](../frontend/src/components/ProfileDirectory.vue)、[ScriptEditor.vue](../frontend/src/components/ScriptEditor.vue)，`/ips`、`/schedule`、`/dashboard`；`ip_account`、`platform_account`。 | Mock 已验证。M 验证档案读写、跨 IP 隔离、脚本侧风格和排期；D 补一期产出试算。真实规范名和负责人待甲方核对，暂停和孵化排期条件待 Q06。 |
| R03 脚本 11 字段、三平台文案、搜索和素材（§4.3、§6） | T05、T07；A05、A07、A14 | M [scripting.py](../backend/app/services/scripting.py)、`ScriptEditor.vue`、[ScriptMaterials.vue](../frontend/src/components/ScriptMaterials.vue)，`/scripts`；`script`、`script_material`。 | Mock 已验证。M `test_script_compliance_review_versions_and_scheduling` 和 `test_workspace_material_upload_search_and_revision_snapshots`。字段必填、枚举、旧文案映射待 Q02。 |
| R04 审核、退回、定稿、排期、发布及版本（§4.3、§5） | T05、T09、T10；A05、A09、A13、A14 | M `scripting.py`、`ScriptEditor.vue`、[ScheduleCalendar.vue](../frontend/src/components/ScheduleCalendar.vue)，`/scripts/{id}/transitions`、`/schedule`；`script_version`、审核记录、排期和审计。 | Mock 已验证。M 审核及排期用例覆盖保留历史、定稿限制和状态保护。真实审批、复修和补录规则待 Q02、Q06、Q09。 |
| R05 词库、三档风险、本地推、历史复查（§4.3、§4.9） | T04、T05；A06、A13 | M `scripting.py`、`ScriptEditor.vue`，`/compliance/words`、`/scripts/{id}/compliance`。W `word_library.py`、`SettingsWorkspace.vue`，`/settings/word-versions`、`/scripts/{id}/compliance-history`；`word_set`、`forbidden_word`、检测留痕及迁移 `20261212_word_enabled.py`。 | Mock 已验证。M 验证三档提示/拦截，W 验证停用、发布、历史版本恢复。真实词条、白名单和误报处理等 Q10（[#3](https://github.com/weiyuzzz/renovation-content-platform/issues/3)）。 |
| R06 私有素材、2 GB、缩略图、封面、标签、引用（§2、§4.4、§6） | T06、T07；A07、A14 | M [material.py](../backend/app/api/material.py)、[multipart.py](../backend/app/api/multipart.py)、[MaterialsLibrary.vue](../frontend/src/components/MaterialsLibrary.vue)，`/materials`、`/material-uploads`、`/materials/{id}/references`；素材、引用和上传任务，迁移 `20261211_material_tags.py`、`20261212_material_multipart.py`。 | Mock 已验证。M 覆盖解码、文件隔离、续传、批量打标、归档保护和历史引用。U 真实组件验证 MySQL/MinIO 隔离恢复。接近上限视频、实际封面流程和生产存储待 Q08/Q11。 |
| R07 竞品账号、视频、拆解、选题池（§2、§4.5） | T08、T14；A08、A12 | M [mock.py](../backend/app/api/mock.py)，适配 `/api/v1/mock/competitor` 与 `/api/v1/mock/imports/competitor`；W `benchmark.py`、`benchmark.py`、`BenchmarkWorkspace.vue`，`/benchmark`、`/topics`，竞品账号、视频、拆解、选题表。 | Mock 已验证。M `test_competitor_mock_and_manual_import`，W 验证人工拆解转选题再建脚本。真实字段、素材授权和数据来源待 Q03（[#4](https://github.com/weiyuzzz/renovation-content-platform/issues/4)、[#6](https://github.com/weiyuzzz/renovation-content-platform/issues/6)）。 |
| R08 周日历、拖改、人工发布登记、1/3/7 日（§2、§4.6、§5） | T09、T10；A09、A13、A18 | M [content.py](../backend/app/api/content.py)、[publication.py](../backend/app/services/publication.py)、`ScheduleCalendar.vue`、[PublicationDetail.vue](../frontend/src/components/PublicationDetail.vue)，`/schedule`、`/schedule/{id}/publication`、`/published-videos/{id}/metrics/{milestone}`；`publish_plan`、`published_video`、`video_metric_snapshot`、`external_ref`。 | Mock 已验证。M `test_workspace_publication_and_playback` 等核对版本、手工登记和三个节点。Q04–Q07/Q12 确认观察、取消、排期、投放关联语义（[#7](https://github.com/weiyuzzz/renovation-content-platform/issues/7)）。 |
| R09 周期看板、待审、IP 对比、均播、爆款与预警（§4.1、§4.2、§5、§10） | T11；A10、A14、A15 | M [analytics.py](../backend/app/services/analytics.py)、[OperationsDashboard.vue](../frontend/src/components/OperationsDashboard.vue)，`/dashboard`；排期、成片、播放快照。D 增 `dashboard_metrics.py` 与 `DashboardTrialMetrics.vue`，复用现有表。 | Mock 已验证。M `test_dashboard_filters_by_beijing_plan_and_publication_days`、`test_dashboard_comparison_pending_and_capacity_follow_ip_scope`；D 两项试算用例及 Chromium 验证。正式口径与真实样本对账待 Q05/Q11/Q12（[#7](https://github.com/weiyuzzz/renovation-content-platform/issues/7)）。完播率加留资分支等待二期数据。 |
| R10 飞书迁移、幂等、异常和抽样对账（§8、§10） | T12、T13、T14；A11、A12、A14、A17 | M [imports.py](../backend/app/services/imports.py) 与适配 `/api/v1/mock/feishu/scripts`、`/api/v1/mock/imports/feishu`；W `mock_migration.py`、`SettingsWorkspace.vue`，`/migration/feishu/sample`、`/migration/feishu/{operation}`；脚本、外部 ID、审计。 | Mock 已验证。M `test_feishu_mock_read_import_idempotent_and_rollback`，W 办理样本预检、异常报告和重跑。Q01/Q02 确认真实导出、稳定键和迁移范围（[#5](https://github.com/weiyuzzz/renovation-content-platform/issues/5)）；免登、审批、消息走授权条件（[#6](https://github.com/weiyuzzz/renovation-content-platform/issues/6)）。 |
| R11 系统设置、模板、审计、部署恢复（§4.10、§6、§9、§10） | T01、T04、T10、T15、T16；A13–A15 | M [compose.yaml](../compose.yaml)、[smoke.mjs](../scripts/smoke.mjs)、`audit_log`。W/U 增设置与审计 `/settings/audit`、`scripts/rehearse-compose-recovery.sh`、`frontend/tests/workspace.mjs`。 | Mock 已验证。W 模拟审计检索和导入模板；U 隔离恢复与场景回归。正式部署、保留、脱敏及权限配置待 Q08/Q09/Q11（[#8](https://github.com/weiyuzzz/renovation-content-platform/issues/8)、[#9](https://github.com/weiyuzzz/renovation-content-platform/issues/9)、#15、#17）。 |

## 非功能需求追踪

| 需求与原文 | 任务／验收 | 实现与证据 | 状态、责任方及解除条件 |
| --- | --- | --- | --- |
| N01 看板首屏 ≤3 秒、列表 ≤1 秒（§9） | T11、T16；A10、A15 | M/D 看板查询，[smoke.mjs](../scripts/smoke.mjs) 验证连通性。 | 性能验收待开始。甲方 Q11 确定数据量、网络和采样口径，研发在目标负载计时。十万线索随二期。 |
| N02 单文件 2 GB，按年容量规划（§4.4、§9） | T06、T15；A07、A15 | M 素材服务和分片、超限拒绝；U 容器中私有存储恢复。 | Mock 已验证。甲方 Q08/Q11 给出样本和存储容量，研发用接近上限视频测试并加计原片、缩略图、历史版本和备份。 |
| N03 工作日 08:00–22:00、维护窗口（§3.3、§9） | T15、T16；A01、A15 | M [health.py](../backend/app/api/health.py) 与 Compose 健康检查，U 隔离端到端运行。 | 真实组件已验证。甲方 Q11 确认拓扑、恢复和监控目标，研发验证目标部署与可用窗口。 |
| N04 权限、敏感日志、密钥和审计留存（§4.10、§9） | T01、T02、T15；A03、A13、A15 | M 开发会话、IP 范围和写入审计，U 授权撤销和脱敏变更查询。 | Mock 已验证。Q09/Q11 确认正式身份与留存策略，研发验证 12 个月审计。客户手机号处理随相关数据进入二期。 |
| N05 日全备、30 天、对象版本和恢复（§9） | T15、T16；A15 | U Actions compose-recovery 真实 MySQL／MinIO 隔离演练。 | 真实组件已验证。Q08/Q11 确认对象版本、备份介质、保留和恢复目标，研发在目标环境演练。 |
| N06 Chrome／企微／微信、移动审批与查看（§3.1、§9） | T02、T16；A02、A14、A15 | U/D Chromium 桌面与模拟移动视口。 | 真实浏览器已验证。甲方确认嵌入入口，研发用微信、企微与实体手机验证。 |
| N07 模块边界、外部 ID、显式降级和环境隔离（§8 及 P0 约定） | T13、T14、T15、T16；A12、A15–A19 | M [应用装配](../backend/app/main.py)、[种子策略](../backend/app/core/seed_policy.py)、`external_ref`；自动化检查生产环境不注册 Mock 工作台。 | Mock 已验证。研发负责完整隔离（#17）和正式路由（#12）；甲方 Q01/Q03/Q04/Q07 确认平台及许可范围（[#6](https://github.com/weiyuzzz/renovation-content-platform/issues/6)）。 |

## 验收反向索引

| 验收 | 需求／工作项 | 核验入口 |
| --- | --- | --- |
| A00、A01、A02 | N03、N06、N07／S0-04、S0-05 | M 健康测试、构建、HTTP smoke；U Actions |
| A03、A04、A05、A06 | R01、R02、R03/R04、R05／T01–T05 | M 会话、档案、脚本回归；W 词库、U 用户管理 |
| A07、A08 | R03/R06、R07／T06–T08 | M 素材及竞品导入；W 拆解选题；U 存储恢复 |
| A09、A10 | R08、R09／T09–T11 | M 排期与看板回归；D 试算 PR；[#7](https://github.com/weiyuzzz/renovation-content-platform/issues/7) 真实对账 |
| A11、A12 | R07/R10、N07／T12–T14 | M 模拟适配、W 迁移预检；[#5](https://github.com/weiyuzzz/renovation-content-platform/issues/5)、[#6](https://github.com/weiyuzzz/renovation-content-platform/issues/6) 授权与迁移 |
| A13、A14、A15 | R01/R04/R05/R08/R11、R03/R06/R10、N01–N07／T01、T04、T07、T10、T12、T15、T16 | W 审计与模拟主旅程；U 恢复与浏览器；[#8](https://github.com/weiyuzzz/renovation-content-platform/issues/8)、[#9](https://github.com/weiyuzzz/renovation-content-platform/issues/9) 正式部署及全链路验收 |
| A16、A17、A18、A19 | N07、R07/R10、R08、R06/N07／PD01–PD04 | M `test_exact_seed_counts_and_reset_keeps_unrelated_records`、飞书与竞品导入测试、发布回填测试、素材隔离和 Mock 门禁 |

配套工单入口：[正式 API #12](https://github.com/weiyuzzz/renovation-content-platform/issues/12)、[通用 CI #13](https://github.com/weiyuzzz/renovation-content-platform/issues/13)、[看板 #14](https://github.com/weiyuzzz/renovation-content-platform/issues/14)、[容器 #15](https://github.com/weiyuzzz/renovation-content-platform/issues/15)、[追踪 #16](https://github.com/weiyuzzz/renovation-content-platform/issues/16)、[隔离 #17](https://github.com/weiyuzzz/renovation-content-platform/issues/17)。#13 可复用 U 的已通过检查，主分支 push 门禁另行验收。#15 可引用 U 的隔离恢复证据，默认及可选 profile、服务故障和重启需核实。

每次变更相关代码、接口或规则时，同步更新对应行、提交 SHA 和证据入口。记录真实环境验收时使用 [验收证据格式](ACCEPTANCE.md#证据格式)，并补齐环境、时间、样本范围、命令、结果和甲方结论。

## 2026-12-14 复核

main 72c11e9 和 PR #26 的 e6a3892 差异、R01–R11、N01–N07 与本批 G03–G06 的核对见 [交接评估](GROWTH-REVIEW.md)。以 [二期测试](../backend/tests/test_growth.py)、[浏览器演练](../frontend/tests/account.mjs) 和 [本轮验收记录](ACCEPTANCE.md) 复核。上文历史 PR 状态不作为重复合并依据。

## V2 个人演练增强

G14–G16 对应 R10、N04、N06–N07 的隔离接入准备及用户增补需求。后端见 [接入测试](../backend/tests/test_connection_trial.py)，页面见 [平台接入](../frontend/src/components/Connections.vue)。合同验证、个人文件导入与真实授权联调分列，后者仍待 Q18。
