# 开发数据与部署环境隔离

当前独立账号接口、数据切换与验证步骤见 [独立账号演练](ACCOUNT-REHEARSAL.md)。下文早期开发记录保留用于追踪。

适用范围为 #17。API 启动与命令行迁移共用配置验证，种子初始化和重置另核对实际连接目标。配置错误会在创建数据库引擎或对象存储客户端前停止，错误文本只标识配置项。

| APP_ENVIRONMENT | APP_DB_NAME | APP_MINIO_BUCKET | Mock、种子和本地素材 |
| --- | --- | --- | --- |
| development | 以 `_dev` 结尾 | 以 `-dev` 结尾，默认 `content-materials-dev` | 显式开启后可用，素材使用 `APP_MOCK_MATERIAL_DIRECTORY` |
| testing | 以 `_test` 结尾 | 以 `-test` 结尾，默认 `content-materials-test` | 显式开启后可用，素材及缩略图暂存使用已配置目录下的 `_testing` |
| staging | 以 `_staging` 结尾 | 配置对象存储时显式指定，以 `-staging` 结尾 | 禁用，拒绝 Mock 专用配置 |
| production | 独立库名，拒绝带有开发、测试或预发布标识的名称 | 配置对象存储时显式指定生产私有桶，拒绝带有其他环境标识的名称 | 禁用，拒绝 Mock 专用配置 |

- 每套环境使用各自的数据库用户和授权范围、库、对象存储账号、私有桶及持久化路径。桶名只是应用校验，部署时用数据库授权和对象存储策略限制账号实际可访问的库和桶。
- staging 和 production 要显式设置 `APP_ENVIRONMENT` 和 `APP_DB_HOST`、`APP_DB_USER`、`APP_DB_PASSWORD`、`APP_DB_NAME`，并启用数据库检查。数据库账号须为非 root，密码须为独立且非默认的秘密，至少 12 字符。从部署密钥存储注入。配置对象存储时同时设置 `APP_MINIO_ENDPOINT`、`APP_MINIO_BUCKET`、`APP_MINIO_ACCESS_KEY` 和 `APP_MINIO_SECRET_KEY`，使用专用服务账号。正式存储能力随正式业务路由交付。
- 开发 Compose 使用 `.env.example` 和开发专用命名卷。测试实例使用独立 Compose 项目名或本地 SQLite。测试 SQLite 内存库用于夹具，文件预览使用带相应环境后缀的文件名。保持 FFmpeg 暂存和素材卷访问权限与环境一致。
- Mock 会话使用随机不透明令牌，服务端按环境和库名散列。独立实例可分别配置至少 12 字符的 `APP_MOCK_SESSION_KEY`（Docker Compose 对应 `MOCK_SESSION_KEY`）。升级到此版本或更换 key 后需重新登录。正式身份源与会话规则由 #2 跟进。

## 操作与数据生命周期

开发按 [README](../README.md#docker-compose) 启动。启用素材 profile 时先设置独立开发 bucket 和根账号，仅将开发容器连接到开发 MinIO。线上部署使用单独的密钥、数据库和存储策略，遵循上述命名约定。

| 操作 | 影响范围 |
| --- | --- |
| `python -m seeds init` | 显式启用的开发或测试库；初始化已有数据集会保留编辑。 |
| `python -m seeds reset` | 同一隔离目标内，事务性重建带种子 namespace 的数据库行。素材文件与已上传对象不由数据库重置清除。 |
| 清理测试数据 | 在测试实例标识与卷、目录、桶名称核对一致后清理专用测试资源。对象存储未完成分片依测试桶的生命周期配置回收。 |
| 正式备份和恢复 | 目标环境策略与授权由部署验收 #8 确认。恢复演练使用专用账号和目标库及目标桶。 |

本地验证使用 `cd backend && python -m pytest -q`。覆盖生产和预发布启动拒绝、默认密钥拒绝、Mock 路由与文件入口关闭、数据库目标校验、测试桶和目录隔离、种子 CLI 禁令、测试重置保留开发库及开发预览。对象存储请求用测试替身核对实际 Bucket 参数。真实目标环境资源授权与生命周期策略仍需在 Q08/Q11 对应环境验收。
