# PlaySpark P0 系统设计

以下文档对应当前仓库实现。游客可从 Home 进入 Play。创作者使用邮箱登录，在创意工坊提交创意和图片，查看生成进度，试玩并发布作品。维护者用日志、PostgreSQL 和阿里云 OSS 核对各环节。产品范围与交付要求见 [PRD](PRD.md) 和 [工程规则](rule.md)。

- [系统架构](ARCHITECTURE.md)
- [核心接口](API.md)
- [数据模型与写入边界](DATA_MODEL.md)
- [Agent 工作流](AGENT_WORKFLOW.md)
- [远端游戏产物协议](ARTIFACT_PROTOCOL.md)
- [安全方案](SECURITY.md)
- [可观测性](OBSERVABILITY.md)
- [已知问题与验收状态](KNOWN_ISSUES.md)
