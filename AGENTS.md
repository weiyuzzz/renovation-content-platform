# 家装多 IP 内容投放管理平台

## 读取顺序

先读 [P0 基线](docs/PRD-P0.md)、[任务表](docs/TASKS.md) 和 [当前进度](docs/PROGRESS.md)。涉及流程或权限时查 [决策记录](docs/DECISIONS.md)，真实字段或授权缺口见 [待确认事项](docs/QUESTIONS.md) 与 [数据映射](docs/DATA-MAPPING.md)。涉及 API、表结构、集成与验收时查对应文档。做前端时同时阅读 [PRODUCT.md](PRODUCT.md) 和 [DESIGN.md](DESIGN.md)。原始需求在本地 `reference/`，校验值记录在 PRD。

## 实施边界

- 按任务 ID 和验收用例施工，当前代码覆盖 S0、P0 开发数据与 Mock 适配、人工登记后端、开发登录和 IP 档案工作台。进入下一阶段前核实任务授权、依赖与待确认项。
- 模块化单体，内部业务身份和外部标识分开。外部集成经适配器，后续 Agent 通过业务服务受权调用。
- 后端强制校验动作与 IP 权限，敏感写操作记录脱敏审计。管理账号与外部凭据使用环境变量，禁止提交到 Git。
- 业务未授权或没有样本时使用有明确来源的人工、导入或测试 Mock，记录无法验证的联调。测试数据和生产数据隔离。
- 每完成任务更新 `docs/TASKS.md`、`docs/PROGRESS.md`；影响跨模块、需求边界或数据完整性的决定写入 `docs/DECISIONS.md`。
- 对应模块更新合同、数据字典与验收证据。报告实际执行的命令和结果。
