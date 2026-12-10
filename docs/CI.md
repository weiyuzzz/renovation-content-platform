# CI 基础检查

`CI / Tests, migrations and HTTP smoke` 在 PR 与 main push 执行。工作流使用每次运行创建的 MySQL 8.4 服务，测试凭据仅用于临时实例。每个 PR ref 只保留最新运行。

从已配置独立开发库的环境复现：

1. 在 `backend` 安装 `requirements-dev.txt` 并运行 `python -m pytest -q`。
2. 在 `frontend` 运行 `npm ci` 和 `npm run build`，构建步骤包含类型检查。
3. 用空的开发库执行 `python -m alembic upgrade head` 和 `python -m alembic current --check-heads`。增量关卡仅在临时 CI 数据库中降级至素材标签 revision，再升级到 head。
4. 从仓库根运行 `bash scripts/ci-http-smoke.sh`，须空出 8000 和 5173，数据库就绪由真实连接验证。

Chromium UI 旅程与备份恢复属于 [#11 的回归工作流](https://github.com/weiyuzzz/renovation-content-platform/pull/11)，可独立查看结果。
