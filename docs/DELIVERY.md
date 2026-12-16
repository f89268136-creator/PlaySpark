# PlaySpark 交付材料

核对日期为 2026 年 12 月 16 日。交付源码位于公开分支 `playspark-p0` 的提交 `60d34d8`，该版本有 10 次提交。默认分支 `main` 目前指向较早的提交。提交表的源码链接应填写交付分支。 [源码仓库](https://github.com/f89268136-creator/PlaySpark/tree/playspark-p0) · [部署包对应提交](https://github.com/f89268136-creator/PlaySpark/commit/60d34d84057d335605a25e6247fddedc21aa3a53)

| 交付项 | 可填写内容与证据 |
| --- | --- |
| 源码仓库 | 提交 `playspark-p0` 分支链接。 [GitHub](https://github.com/f89268136-creator/PlaySpark/tree/playspark-p0) |
| Demo 地址 | 按本地运行方式提交。Linux Docker 环境启动后访问 `http://app.localhost:8080/`。ECS 演示通过云助手端口转发访问，公网评审地址尚未提供。 [完整启动方式](../部署命令.md) |
| 启动命令 | 将 `.env.example` 复制为 `.env`，填写数据库密码、签名密钥、OSS 和模型配置后，在仓库根目录运行 `docker compose up -d --build`。Compose 启动 PostgreSQL、API、Worker、游戏资源网关和 Caddy，外部对象存储使用阿里云 OSS。 [启动命令](../部署命令.md#3-部署) · [Compose](../compose.yaml) |
| 测试数据 | ECS 录屏中的 PostgreSQL 查询显示 3 款已发布游戏。《轨道拾星》《回声接力》为预置游戏，《贪吃蛇》的来源为 `generated`、任务状态为 `succeeded`，录屏展示了它的实际游玩。全新数据库自动导入两款预置游戏，评审可通过 Create 复现第三款。 [数据库截图](delivery-db.png) |
| 环境变量 | 提交模板和说明。SMTP 用于邮箱验证码，录屏使用已有账号登录。 [.env.example](../.env.example) · [变量用途](../README.md#docker-一键部署) |
| 系统设计文档 | 已整理架构图、核心接口、数据模型、Agent 工作流、远端产物协议、安全、可观测性和已知问题。 [系统设计索引](SYSTEM_DESIGN.md) |
| 演示视频 | 原始录屏位于交付目录。 [PlaySpark-demo.mp4](../交付/07-演示视频/PlaySpark-demo.mp4) |
| 技术栈 | React、TypeScript、Vite 负责界面和构建。FastAPI 提供接口并与 LangGraph 共用 Python 校验模型。PostgreSQL 处理事务和持久化任务，阿里云 OSS 交付私有产物。Worker 调用 Qwen3.8 Flash 的 OpenAI 兼容接口。Caddy 按域名分流，Docker Compose 统一启动。 [选型及取舍](TECHNICAL_DESIGN.md#1-技术选型与取舍) |
| 测试与验证证据 | 部署包对应版本本地前端构建和 Compose 配置检查通过，后端测试 59 项通过、2 项跳过。另有 ECS 启动、数据库发布记录和实际游玩证据，录屏无法单独确认 ECS 运行的提交 SHA。 [验证记录](VALIDATION.md) · [ECS 启动截图](deployment-verification.png) |
| 完成度说明 | 核心功能、Mock 范围、未验收项和一周迭代计划见下文。 [完成度](#完成度) |
| AI 协作记录 | 使用作者已填写的版本，包含贡献比例、关键指令、Review、测试方法和修复实例。 [AI 协作记录](AI_COLLABORATION.md) |

## 完成度

- 已完成邮箱密码登录、Home、Play、Create 任务编排、试玩、发布、数据库迁移、私有 OSS 游戏包交付和容器日志。已在 ECS 看到公开的 Create 作品及三条发布记录。
- 浏览器自动化使用受控模型与内存对象存储。GitHub OAuth 和邮箱验证码测试使用模拟提供方和模拟邮件投递。另有真实 Qwen 与 OSS 的联调证据，真实 SMTP 投递和正式 GitHub OAuth 回调仍待验收。 [验证记录](VALIDATION.md)
- 一周内优先补齐干净环境的 Compose 端到端验收和固定演示数据，再验证真实 SMTP 与 OAuth，最后改进生成超时恢复、试玩场景覆盖和孤立 OSS 对象清理。 [已知问题](KNOWN_ISSUES.md)
