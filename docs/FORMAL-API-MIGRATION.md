# 正式 API 接入准备

当前独立账号接口、数据切换与验证步骤见 [独立账号演练](ACCOUNT-REHEARSAL.md)。下文早期开发记录保留用于追踪。

本页对应 #12。现有 Mock 契约见 [API](API.md)。业务服务接收已有的 `Actor` 和数据库连接，认证入口负责构造 Actor 并确定生产数据范围。现有 `/api/v1/mock/workspace` 契约保持可测试。正式路由接入需等待 #2 的身份源和正式角色/IP 规则。

| 模块 | 当前入口（Mock 工作台） | 可复用的业务实现与待迁移点 |
| --- | --- | --- |
| IP 档案 | `/ips`、`/ips/{id}` | `app.services.ip_profiles` 已抽出权限受控列表、详情、绑定账号及统计。档案写入、编导候选与会话目前留在工作台。 |
| 脚本与词库 | `/scripts`、`/scripts/{id}/transitions`、`/compliance/words` | 核心读取、状态流转和检测复用 `scripting`。词库管理见 PR #10。核对写入角色、历史快照与审批约束。 |
| 素材 | `/materials`、`/material-uploads` | 复用 `materials` 和对象存储控制。迁移须同时保护文件下载、缩略图、引用、分片和批量操作。 |
| 排期与发布 | `/schedule`、`/schedule/{id}/publication`、`/published-videos/{id}/metrics/{milestone}` | 复用 `publication` 和脚本审核状态，继续使用内部 ID 贯通成片与快照。 |
| 看板 | `/dashboard` | 复用 `analytics`，继承数据范围与统计口径。开发指标见 PR #18，正式核对见 #7。 |
| 对标、选题、审计 | `/benchmark`、`/topics`、`/settings/audit` | PR #10 中的模拟实现。审核合并后再梳理角色、来源和审计脱敏策略。 |

接入正式路由时，先让认证依赖提供服务端 Actor，禁止从请求参数覆盖角色或数据范围。对首个正式模块验证匿名拒绝、角色拒绝、IP 越权、数据隔离、Mock 状态不受影响，并检查正式 OpenAPI。当前提交验证共享 IP 读取服务和工作台既有入口。
