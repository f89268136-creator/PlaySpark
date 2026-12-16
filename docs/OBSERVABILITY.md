# PlaySpark P0 可观测性

- **请求**。在前端和 API 日志用 `requestId` 对照路由、状态与耗时。浏览器的初始化结果通过 `parentRequestId` 关联游戏详情请求。
- **任务**。用 `jobId` 关联创意工坊、`generation_jobs`、`job_events` 和 Worker 日志，确认失败发生在审核、模型调用、试玩或上传阶段。
- **发布与资源**。先按 `gameId` 查询当前发布版本，再按 `versionId` 对照版本元数据、资源网关日志与 OSS 对象。DBeaver 应选择预览实际使用的 schema，避免读到另一套同名表。

本地预览写入 `logs/frontend.log` 与 `logs/backend.log`。Docker 部署下运行 `docker compose logs -f --tail 100 web api worker runtime`。日志输出省略请求正文、查询参数和预览凭证。[日志说明](../README.md#服务日志)
