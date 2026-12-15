# 实际验证记录

| 项目 | 实际结果 |
| --- | --- |
| Compose 配置 | Docker Compose v2.40.3 执行 `config --quiet` 通过。当前环境缺 Docker Engine，容器启动待联调。 |
| 数据库 | 在独立 PostgreSQL 16 测试库执行 `alembic upgrade head` 和 `alembic check`，迁移成功且模型无未同步变更。 |
| 前端 | 从 FastAPI 的 OpenAPI 生成 TypeScript 类型，执行 `npm run build`，类型检查和 Vite 构建通过。 |
| 模块测试 | 检查已定义的 12 条应用接口、会话和游客访问、任务归属与幂等、Worker 租约超时、私有预览与发布、输入拒绝、可选节点跳过和两轮返工上限。 |
| 浏览器流程 | 使用构建后的前端、真实 PostgreSQL 16、Edge、受控模型和内存存储完成公开样例加载、注册登录、图片上传、任务生成、页面刷新恢复、试玩、发布、退出和游客游玩。 |

`backend/tests/test_contract.py` 和 `backend/tests/test_workflow.py` 记录接口和工作流验收。`backend/tests/test_browser.py` 记录浏览器链路。设置 README 中的测试环境变量后运行全套测试，实测共 11 项通过。

## 2026-12-15 优化验证

| 范围 | 结果 |
| --- | --- |
| 前端 | 浏览器验证搜索与标签组合筛选、刷新后保留筛选状态、清除筛选，以及 390 px 窗口下的首页。生成进度遇到一次 503 后自动恢复。 |
| 后端 | 同一游戏版本的预热请求只读取一次 manifest。匹配 ETag 时返回 304，测试记录的对象存储读请求为 0。撤下发布后，带旧 ETag 的请求返回 404。 |
| Agent | 测试覆盖明确禁用配乐、音效或动画、浏览器缺失、可判定的 JavaScript 失败及两轮返工上限。 |

前端生产构建通过。Python 全套测试使用 Edge 和临时 PostgreSQL 测试 schema，20 项通过。浏览器生成测试仍使用受控模型和内存对象存储。

## 待联调

- 通过 Docker Engine 验证从干净环境构建并启动 Compose 服务。
- 用指定阿里云 OSS 私有 Bucket 验证上传和真实对象请求。按 `OSS_REGION`、`OSS_ENDPOINT`、`OSS_BUCKET` 配置服务，凭证由运行环境提供。
- 用指定模型验证图文输入、结构化回复、内容判断和生成质量，并通过真实 Create 路径发布第三个游戏。
- 录制最终演示并保存可提交的脱敏证据。
