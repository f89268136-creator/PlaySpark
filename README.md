# PlaySpark

游念把游戏创意变成可以试玩和发布的网页游戏。创作者可以描述规则、上传图片并查看生成进度。游客可以直接游玩已发布游戏。

## Docker 一键部署

首次部署时，由部署者将 [`.env.example`](.env.example) 复制为项目根目录的 `.env` 并填写配置，也可直接注入主机环境变量。需要准备阿里云 OSS Bucket 和支持图文输入、JSON 输出的 OpenAI 兼容模型。OSS 和模型凭证由服务端读取，用户打开网站即可游玩，登录后即可创作。

```sh
docker compose up -d --build
```

Compose 启动 PostgreSQL、API、Worker、游戏资源网关和 Caddy，自动运行数据库迁移，并在 OSS 配置齐备后导入两份预置游戏。使用 Create 生成并发布第三个游戏，复现完整演示。

首次构建需要访问镜像仓库及 Debian、PyPI、npm 和 Playwright 的下载源。PostgreSQL、Python、Node.js 和 Caddy 默认从 Amazon ECR Public 拉取，uv 从 GHCR 拉取。如果部署环境使用 Docker Hub，可在 `.env` 中设置 `DOCKER_OFFICIAL_IMAGE_PREFIX=docker.io/library`。

- 本机运行时使用默认配置，启动后打开 [应用首页](http://app.localhost:8080)。
- 公网部署时，将两个不同的域名解析到服务器，分别设置为 `APP_ORIGIN` 和 `RUNTIME_ORIGIN`，例如 `https://play.example.com` 和 `https://games.example.com`。将 `WEB_HTTP_PORT` 和 `WEB_HTTPS_PORT` 设为 `80` 和 `443`，在服务器防火墙中开放对应的 TCP 端口。Caddy 自动签发并续期证书，证书保存在 Docker 卷中。将应用域名发给用户即可。

| 变量 | 用途 |
| --- | --- |
| `POSTGRES_PASSWORD` | Compose 内 PostgreSQL 的应用密码。公网部署时设置随机字母和数字组成的密码。 |
| `APP_ORIGIN`、`RUNTIME_ORIGIN` | 浏览器访问应用和游戏的地址。包含协议和非默认端口，末尾省略斜杠。 |
| `WEB_HTTP_PORT`、`WEB_HTTPS_PORT` | Caddy 的 HTTP 和 HTTPS 监听端口，同时用于 Compose 对外映射。 |
| `PREVIEW_SECRET` | 应用生成短时预览链接的签名密钥。部署时通过运行环境提供随机值。 |
| `OSS_REGION`、`OSS_ENDPOINT`、`OSS_BUCKET` | 阿里云 OSS 地域、服务端访问地址和 Bucket。 |
| `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`、`OSS_SECURITY_TOKEN` | 本地 OSS 凭证。使用 STS 时填入临时令牌。 |
| `OSS_API_*`、`OSS_WORKER_*`、`OSS_RUNTIME_*` | 分角色授权的凭证。API 写入上传素材，Worker 读取素材并读写生成包，资源网关只读生成包。 |
| `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` | Worker 使用的模型 API 基础地址（例如带 `/v1` 路径）、模型名和密钥。 |
| `MODEL_WIRE_API` | 默认用 `chat_completions`。提供方使用 `/responses` 时填 `responses`。 |
| `CREATOR_DAILY_JOB_LIMIT`、`CREATOR_STORAGE_LIMIT_BYTES` | 每账号配额，默认每天 10 次生成和 268435456 字节图片存储。生成配额在北京时间零点重置。 |
| `MODEL_PRICE_CURRENCY`、`MODEL_INPUT_PRICE_PER_MILLION`、`MODEL_OUTPUT_PRICE_PER_MILLION` | 每百万输入和输出 token 的价格与三字母币种，默认币种为 `CNY`。单价留空时仍记录 token，配置两项后展示模型成本估算。 |
| `GITHUB_OAUTH_CLIENT_ID`、`GITHUB_OAUTH_CLIENT_SECRET` | 可选。两项均配置时显示 GitHub 登录和绑定入口。在 GitHub OAuth App 中登记应用域名下的 `/api/v1/auth/oauth/github/callback` 完整 URL。 |
| `SMTP_HOST`、`SMTP_PORT`、`SMTP_FROM` | 邮箱验证的 SMTP 服务器、端口和发件地址。默认使用 465 端口和 TLS。使用 STARTTLS 的服务填写 587 端口并设置 `SMTP_USE_SSL=false`。 |
| `SMTP_USERNAME`、`SMTP_PASSWORD` | SMTP 认证用户名和密码或应用授权码。填写在服务器环境或本地 `.env`。 |

## 本地预览（无需 Docker）

启动前将 `DATABASE_URL` 指向要使用的 PostgreSQL 数据库，并配置上述 OSS 和模型变量。预览从项目根目录的 `.env` 加载配置，已设置的环境变量优先。API、Worker 和资源网关共用 `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET` 和可选的 `OSS_SECURITY_TOKEN`。

```powershell
cd frontend
npm ci
npm run build
cd ../backend
uv sync
# 使用 Playwright 自带的 Chromium，或设置 INSPECTION_BROWSER_EXECUTABLE 指向已安装的浏览器
uv run playwright install chromium
uv run python -m scripts.preview
```

启动时自动执行数据库迁移，并在缺少示例游戏时导入。打开 [本地预览](http://127.0.0.1:4173) 即可游玩或登录创作。重启后从同一个 PostgreSQL 数据库和 OSS Bucket 读取原有数据。

## 服务日志

本地预览启动后，日志实时写入 `logs/frontend.log`（页面、静态资源、接口访问和浏览器游玩结果）和 `logs/backend.log`（API、Worker、Agent 步骤和游戏资源网关）。文件使用 UTF-8，每个文件达到 5 MiB 时轮转，保留 3 份历史。以下命令在项目根目录运行。

```powershell
Get-Content .\logs\frontend.log -Encoding UTF8 -Tail 50 -Wait
Get-Content .\logs\backend.log -Encoding UTF8 -Tail 50 -Wait
```

Docker 部署使用容器日志及自动轮转。查看前端入口用 `web`，后端用 `api worker runtime`。浏览器游玩结果由 API 接收，日志中标记为 `[browser]`。

```sh
docker compose logs -f --tail 100 web api worker runtime
```

接口用 `requestId` 对照前后端，浏览器游玩结果用 `parentRequestId` 查对应的游戏详情请求。创建过程可按 `jobId` 查找，资源交付可按 `gameId` 或 `versionId` 查找。Python 容器日志默认使用可读文本，可通过 `PLAYSPARK_LOG_FORMAT=json` 切换为逐行 JSON。

## 验证

```sh
cd frontend
npm ci
npm run build
cd ../backend
uv sync
uv run pytest -q
```

浏览器验收可设置 `INSPECTION_BROWSER_EXECUTABLE` 为已安装的 Chromium 或 Edge 路径。若同时设置 `PLAYSPARK_BROWSER_DB_URL`，使用专用测试 PostgreSQL 及临时 schema。测试使用受控模型和内存存储，真实外部服务使用上面的启动流程验证。[验证记录](docs/VALIDATION.md)

接口变更后，在应用运行时用 `npm run api:types` 根据 FastAPI OpenAPI 更新前端类型。开发进度见 [STEP](docs/STEP.md)，当前交付状态见 [DELIVERY](docs/DELIVERY.md)。
