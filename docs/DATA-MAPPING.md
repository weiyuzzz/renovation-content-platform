# P0 数据与外部字段映射

当前数据集标识为 `p0-demo-v1`。以下映射以 V1.0 字段名称与开发 DTO 为依据。真实列名、数据类型、授权和平台指标语义等待甲方样本核对。标为“待确认”的内容可用于开发验证，不能作为真实迁移的合同。

| 来源 | 模拟字段和来源键 | 内部目标 | 真实字段／语义 |
| --- | --- | --- | --- |
| 飞书多维表格 | `source_key`，示例 `mock-feishu-row-001` | `external_ref` 的 `provider/namespace/object_type/external_id` 唯一键，映射 `script.id` | 真实表与记录标识、跨表去重规则待确认 Q01 |
| 飞书 IP/人员 | `ip_key`，示例 `mock-ip-01`；导入操作者来自开发用户 | `external_ref` 中测试 IP 映射、`script.ip_id`、`created_by` | IP 档案和人员 ID 映射、历史署名待确认 Q01/Q02 |
| 飞书脚本 | `title`、`content` | `script.title`、`script.draft_content`，导入起始状态为草稿 | 标题、旧状态、附件、版本和必填规则待确认 Q02 |
| 竞品账号 | `source_key, platform, name, follower_count, direction, notes` | `benchmark_account` 与独立外部映射，来源为 `mock` 或 `manual` | 爬虫源账号键、抓取时间和稳定身份待确认 Q03 |
| 竞品视频 | `source_key, account_key, url, views, likes, comments, collected_at` | `benchmark_video`、归属对标账号和映射；允许指标为 `null` | URL 规范、视频 ID、时间窗、采集字段和素材权限待确认 Q03 |
| 抖音发布 | `platform_account_id, external_video_id, url, published_at` | `published_video` 用内部 ID，外部 ID 按账号命名空间映射 | 外部视频 ID、账号口径、标题变化及重复发布待确认 Q04/Q06 |
| 抖音播放 | `milestone, observed_at, views, likes, comments, completion_rate` | `video_metric_snapshot` 唯一键 `(video_id,milestone)`；0 是记录值，`null` 表示未知 | 首/三/七日截止时间、回填更正和指标精度待确认 Q05 |
| 千川 / 本地推 | `advertiser_external_id, campaign_external_id, published_video_id` | `CampaignVideoReference` 草案，通过内部成片 ID 关联 | 实际平台、ID、广告报表与操作字段待确认 Q07。当前无广告数据或操作实现。 |
| 测试素材 | `provider=fixture`、`object_key`、`kind/mime/bytes` | `material` 测试媒体记录；没有文件的条目明确标 `metadata_only` 或 `failed` | MinIO 桶、对象版本和真实媒体规则待确认 Q08 |
| 审计 | 操作者、动作、对象、结果、请求键和前后值 | `audit_log`；基线包含提交、审核、发布、播放回填和词条事件 | 生产审计留存与可见矩阵继续按 V1.0 与 D11 确认 |

## 飞书 11 字段

| 原文列名 | 开发 DTO 字段 | 当前开发形状 |
| --- | --- | --- |
| 内容提供方 | `content_provider` | 文本或空 |
| 施工阶段 | `construction_phase` | 文本或空 |
| 主体内容 | `main_content` | 文本或空 |
| 内容开头 | `opening` | 文本或空 |
| 中段内容 | `middle` | 文本或空 |
| 内容结尾 | `ending` | 文本或空 |
| 违禁词核查表 | `compliance_checklist` | 人工核查文本数组 |
| 多平台发布文案 | `platform_copy` | 抖音、小红书、朋友圈键名到文本或空 |
| 封面标题参考 | `cover_title_reference` | 文本或空 |
| 分平台备选标题 | `alternative_titles` | 同上三个渠道键名到标题数组 |
| 视频标签参考 | `video_tag_references` | 文本标签数组 |

开发 DTO 固定 11 键并拒绝额外字段，内容必填及真实列类型等待 Q02。模拟导入按来源键识别原样重试，同键异内容返回冲突；整批回滚，测试不产生残缺写入。真实数据到位后，首先更新本页、数据字典和 API，补充迁移对账及真实来源适配器，再更新业务规则中确有差异的部分。

## 开发前提和来源隔离

`seed_namespace` 标识本次模拟数据及在模拟流程中新写入的记录。重置按该标识清理并重建，其他记录不进入清理条件。竞品的种子、Mock 批次与人工 JSON 批次使用独立来源命名空间，便于检查各条通路。飞书为 Mock 读入；抖音人工流程记录 `source=manual`，同时 API 明示 `mode=mock`。

## 对标与迁移的测试映射

- 对标账号和视频沿用已有竞品 DTO。入库分别保存 `seed`、`mock`、`manual`，外部键按来源命名空间去重。人工拆解记录另存于 `benchmark_analysis`，选题和后续草稿以内部 ID 关联，编导接触的拆解、选题和脚本均受目标或所属 IP 限制。
- `fixture-v1` 暂用既有 `FeishuScript` 规范。每行必须有 `source_key`、`ip_key`、`title`、11 字段 `content`；`ip_key` 只解析开发种子中的飞书测试映射。内置源和人工测试 JSON 使用独立来源命名空间。错误报告给出行号、字段和错误码。通过的记录按 IP 核对并导入为草稿。真实导出列名、员工/脚本键、附件、版本和历史状态仍按 Q01/Q02 确认。

## draft-v1 独立账号草稿

转换器以 source_table 生成稳定命名空间，source_key 为原表记录唯一键。ip_key 精确匹配标准名，解析成当前库 ID 后计算内容摘要。跨库复用同一份标准模板，预检结果仅用于本库。记录只生成 draft，版本、审核、发布与历史附件不自动推断。字段、样本和转换命令见 [指南](ACCOUNT-REHEARSAL.md)。

## G13 外部数据合同与离线预览

以下为内部规范化输入。平台原字段、权限、时间和金额单位待授权样本确认。使用 `backend/mocks/growth.py` 及既有飞书样例测试，未接入线上账号、消息通道或投放操作。

| 对象 | 字段及边界 |
|---|---|
| 飞书脚本与身份 | 复用 FeishuScript 的来源键、IP 键与脚本内容。FeishuIdentity 的 tenant_key 与 open_id 共同标识外部主体，不接收内部角色。实际登录、用户绑定和授权未开放。 |
| 飞书通知 | FeishuNotice 仅含接收人、脚本引用、版本与提交、定稿或退回事件。预览只生成模拟文字，不发送。 |
| 抖音播放 | 复用 DouyinPlaybackReader 与 PlaybackEntry。按账号和外部成片键查阅，保留观察时间，缺数与零值分开。 |
| 巨量日消耗 | DailySpend 要求明确 CNY、元金额、业务日期、曝光、点击和表单。以广告主与计划外部键的组合查找内部计划名，未映射、重复计划日或点击超过曝光拒绝。原始金额单位由未来适配器按真实合同转换。 |
| 企微客资 | WeComContact 保留企业、客户、事件及带时区的接触时间。按企业与事件号生成来源摘要，使用北京时间自然日。姓名和手机号默认隐藏。缺获授权字段、来源或明确关联计划时需人工核对，不能由客户号推断手机号。 |

`app/services/external_preview.py` 只生成待验证输入。真实接入仍须通过内部业务服务执行授权、去重和审计。不得将客资输入对象直接写入日志。

## G14–G16 个人样本

- 飞书沿用 draft-v1 列名与校验。在线取 record_id，文件使用文本记录ID。用同一 table_id 保持跨入口去重。IP标准名精确匹配；复杂字段请先整理成文本。单条确认后也只建草稿。
- 抖音由授权账号配置的抖音号匹配 platform_account.handle，item_id 匹配登记的作品ID，statistics 中的 play_count、digg_count、comment_count 对应播放、点赞和评论。文件采集时间按 ISO 日期时间处理，未带时区按北京时间。线上使用采样时刻，不倒填过往节点。未知作品可预览，不自动建账。
- 巨量、企微和飞书身份、通知仍用既有合成合同。样例不代表真实平台权限、签约规则或扣费结果。模板及操作见 [个人试用](PERSONAL-TRIAL.md)。

## G17–G20 统计派生

下次跟进时间保留时区输入，提醒索引转换到 UTC，今日边界按北京时间。首次签约冻结内部负责人 ID，不采用自由填写的跟进人或设计师作为主键。经营报表按签约日期汇总金额，日消耗按原计划和日期取最新修订。原表单数为零时表单成本留空，签约及有效线索成本各自使用独立分母。
