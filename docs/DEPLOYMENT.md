# 保护模式部署与监控

本工具启动独立账号工作台。只允许 staging、production，自动关闭模拟数据、投放与客资演练、平台接入实验和 V3 模型演练。需要外部 MySQL 8.4、预建的 HTTPS MinIO 桶及提供 HTTPS 的同机入口代理。Compose 不创建正式库、桶和账号，不自动迁移。禁止部署个人试用包。建议先走隔离演练与人工验收。

## 核对环境

使用 Docker Engine 25+ 和 Compose 2.30+，在仓库外准备权限为 600 的私密配置文件，每行一个 KEY=value，使用原始值，不加引号。文件只注入 API 和监控容器，限制主机、Docker 管理及日志读取权限。

| 配置 | 约束 |
| --- | --- |
| APP_ENVIRONMENT | 明确填写 staging 或 production |
| APP_DB_HOST、APP_DB_PORT、APP_DB_NAME | 私有受控网络中的独立库，默认 3306。预发库名以 _staging 结尾。跨主机需受保护的链路，本工具不配置数据库 TLS |
| APP_DB_USER、APP_DB_PASSWORD | 专用非 root 账号。执行迁移时单独提供获批的 DDL 账号，运行时收回建表权限 |
| APP_MINIO_ENDPOINT、APP_MINIO_BUCKET | HTTPS 源地址和现有桶名，预发桶名以 -staging 结尾。私有 CA 可单独只读挂载并配置 AWS_CA_BUNDLE |
| APP_MINIO_ACCESS_KEY、APP_MINIO_SECRET_KEY | 专用服务账号，允许桶检查和业务所需对象、分片权限 |
| APP_ENABLE_MOCK_DATA、APP_CHECK_DATABASE | 保持默认 false 和 true。不要提供本地素材目录、Mock 参数或个人试用密钥 |

## 执行顺序

在仓库根目录执行。以下示例针对预发环境。项目名、配置文件路径、端口按环境独立设置。不要打印展开后的 Compose 配置。

```bash
export ZHUZUO_ENV_FILE=/etc/zhuzuo/staging.env
export ZHUZUO_WEB_PORT=18080
release_stack() {
  docker compose -p zhuzuo-staging -f infra/release/compose.yaml "$@"
}
release_stack config -q
release_stack build
release_stack run --rm --no-deps api python -m app.release config
```

先检查备份可恢复性、目标库与桶、代码提交、镜像摘要、迁移 SQL 和停写窗口。审批后另行运行迁移。空库初始化时由管理员安全注入一次性 BOOTSTRAP_USERNAME 和 BOOTSTRAP_PASSWORD，随后清除。已有账号时跳过初始化。

```bash
release_stack run --rm --no-deps api python -m alembic upgrade head
# 仅在新的独立空库上执行
release_stack run --rm --no-deps -e BOOTSTRAP_USERNAME -e BOOTSTRAP_PASSWORD api python -m app.bootstrap
```

切换到运行账号。检查数据库迁移版本与镜像一致、桶可访问，再启动。

```bash
release_stack run --rm --no-deps api python -m app.release check
release_stack up -d --wait
release_stack ps
release_stack exec -T monitor python -m app.release monitor
release_stack logs --tail 20 monitor
```

只发布回环 Web 端口，API 不直出。由外层代理强制 HTTPS、合法域名与上传限制，保留路径并禁止缓存 API。核对 /api/v1/runtime、登录安全 Cookie、IP 隔离、词库发布和素材读写，确认后才放流量。TLS 证书续期、备份、恶意请求防护和外部通知由部署方配置。

## 告警与回退

监控约每分钟输出一条 JSON，包含 UTC 时间、耗时、状态与 config、mysql_schema、minio、web_api 结果。单次 monitor 失败返回非零。web_api 经 Web 代理访问 /api/v1/ready，数据库跳检也视作失败。Docker 另查 Web 首页和 API。日志本地轮转，单容器最多 5 份，每份 10 MB。建议将 alert、容器 unhealthy 或持续无心跳转入甲方监控，接收人和阈值待确认。告警不触发自动重建或数据回滚。

故障时先停止入口写入，检查依赖、迁移版本、桶访问与代理。保留故障现场和一致性备份。按审批恢复匹配的应用、数据库与对象快照，重新检查并验收后放流量。已有模板或计划时禁止直接降级删除。勿清空卷或覆盖原库。

CI 使用 `bash scripts/check-release.sh` 创建独立临时项目和自签名测试证书，迁移空库、创建模拟桶、验证页面和模式，停掉临时对象存储验证告警，清理该项目。仅供隔离主机使用，正式部署不加载 rehearsal.yaml。
