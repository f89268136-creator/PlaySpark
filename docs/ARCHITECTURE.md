# PlaySpark P0 系统架构

```mermaid
flowchart LR
    Browser["浏览器 · React / TypeScript"]
    Frame["隔离 iframe · 游戏运行区"]
    Web["Caddy · 静态前端和反向代理"]
    API["FastAPI · Auth / Home / Play / Create"]
    Worker["独立 Worker · LangGraph"]
    Check["Playwright · Chromium 试玩"]
    Runtime["FastAPI · 游戏资源网关"]
    DB[("PostgreSQL · 业务数据与任务队列")]
    OSS[("阿里云 OSS · 私有素材与游戏包")]
    Model["OpenAI 兼容图文模型"]
    Init["初始化服务 · Alembic 和样例导入"]

    Browser -->|页面和同源 API| Web
    Browser -->|挂载| Frame
    Frame -->|独立游戏域名| Web
    Web -->|应用域名下的 API| API
    Web -->|游戏域名下的资源| Runtime
    API -->|账号、素材记录、任务与发布| DB
    API -->|写入素材、读取 manifest| OSS
    Worker -->|领取任务、持久化步骤和版本| DB
    Worker -->|读取素材、上传并读回游戏包| OSS
    Worker -->|按节点请求图文推理| Model
    Worker -->|在检验节点试玩候选包| Check
    Runtime -->|校验公开版本或草稿状态| DB
    Runtime -->|读取清单和文件| OSS
    Init -->|迁移与样例元数据| DB
    Init -->|上传样例产物| OSS
```

- **前端**使用 React Router 管理四个页面，使用 TanStack Query 缓存会话、游戏列表和任务状态。TypeScript 接口类型由 FastAPI 的 OpenAPI 生成。[前端入口](../frontend/src/app/App.tsx) · [接口类型](../frontend/src/api/schema.ts)
- **应用 API 与 Worker**分进程运行。Create 提交返回 `202` 和任务 ID。Worker 从 PostgreSQL 领取任务并更新阶段，前端按任务 ID 轮询，进入终态后停止。[应用入口](../backend/app/api/main.py) · [Worker](../backend/app/worker/main.py)
- **部署**由 Docker Compose 启动 PostgreSQL、迁移与种子数据、API、Worker、游戏资源网关及 Caddy。FastAPI 和 LangGraph 共用 Python 类型、数据访问和存储实现。服务端通过环境变量接入 OSS 与模型。[技术选型](TECHNICAL_DESIGN.md#1-技术选型与取舍) · [启动说明](../README.md#docker-一键部署)
