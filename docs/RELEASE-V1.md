# V1.0 候选版交付与恢复

候选版仅用于隔离演练。运行方式见 [独立账号演练](ACCOUNT-REHEARSAL.md)。以通过回归的 RC3 提交为 V1 维护起点，收到真实数据后在该提交上另开 release/1.0，修复按需同步至二期。正式包只取验收后的 V1 提交。二期使用另一个数据库和对象桶，禁止让高版本迁移触及 V1 库。

## 迁移和核对

1. 原始导出、附件与导出校验值只保存到受控目录。按演练指南生成草稿批次。存在历史版本时，在 backend 执行 `python -m app.history_check export.csv history.json originals/`，可附加与草稿转换一致的 --columns 映射。
2. history.json 为数组。每条记录从版本 1 开始连续，files 提供相对路径和 SHA-256，包含版本正文及附件。状态支持 draft、submitted、returned、approved、published，后三种要求审核人和带时区审核时间，published 另需唯一来源成片键。

```json
[{"source_key":"001","version":1,"author":"staff-1","status":"approved","reviewer":"staff-2","reviewed_at":"2026-01-02T12:00:00+08:00","files":{"001/v1.txt":"替换为小写 SHA-256"}}]
```

3. 预检只校验结构、文件及部分关联。实际审批状态、人员、版本和原附件需拿到样本确认映射，尚不自动写入。正式切换前逐 IP 对总数和差异，保留源键和批次报告。一个 IP 全程试运行、看板与人工逐项零差异、全量迁移通过后才签发正式包。

## 备份和回退

- 目标主机需要 Linux、MySQL 8 客户端、GnuPG、flock、gzip。单独备份用户导入并核对恢复公钥，私钥离线。DB_OPTIONS 指向 0600 的绝对路径 MySQL [client] 配置，使用受限只读备份账号和校验证书的连接。APP_DB_NAME 指定库，BACKUP_DIR 为 0700 的独立绝对路径，BACKUP_RECIPIENT 为经核验的公钥完整 40 位指纹。四个变量由专用账户的受保护文件导出。配置每日任务并监控退出码和最近成功时间，例如
```cron
15 2 * * * . /etc/rcp/backup.env && /opt/rcp/scripts/backup-mysql.sh
```
- 成功后清理同库超过 30 天的完整备份及校验文件。禁止备份期间执行 DDL。备份另存异地。先在隔离环境 sha256sum -c 校验，再用 gpg 解密、gzip -t 检查，解压至全新空库。恢复后清空 user_session 和 mock_workspace_session，核对迁移版本和业务数据。
- 私有桶预建后在 backend 通过临时管理身份运行 `python -m app.version_bucket --enable`，去掉 --enable 可只读核验。版本管理不能替代异地副本。恢复时按备份时点取对应对象版本，校验素材引用与下载。切换前停写、保留原库原桶和应用版本，失败时先冻结新增写入并对账再回退。
- 尚未在甲方环境安装定时任务、启用版本控制或完成灾备演练。上线前还需真机、HTTPS、并发及 12 个月审计保留策略验证。
