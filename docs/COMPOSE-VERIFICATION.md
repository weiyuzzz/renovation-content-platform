# Compose 启动与可选服务检查

在 Docker Engine、Compose V2、Node 22+ 的环境从仓库根运行 `bash scripts/check-compose-profiles.sh`，或查看 **Compose profiles** workflow。检查在随机命名的 Compose 项目中运行，使用临时测试凭据，退出时清理本次项目的卷。默认本地端口为 54700–54703，可分别用 `P0_PROFILES_API_PORT`、`P0_PROFILES_WEB_PORT`、`P0_PROFILES_MINIO_PORT`、`P0_PROFILES_CONSOLE_PORT` 修改。

脚本检查默认服务、迁移、FFmpeg、HTTP 代理与健康、保留卷的 down/up、assets 和 queue 启动、MinIO 就绪与 Redis PING。选配服务启动前后均核对 MySQL 种子记录数量。

现有 [#11 恢复验证](https://github.com/weiyuzzz/renovation-content-platform/actions/runs/48639399013) 提供 MySQL 中断时的 API 503、重启恢复、私有 MinIO 上传/读取以及对象备份恢复证据。目标环境配置和真实存储策略由 [#8](https://github.com/weiyuzzz/renovation-content-platform/issues/8) 跟踪。
