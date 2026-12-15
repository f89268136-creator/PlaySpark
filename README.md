# PlaySpark

游念把游戏创意变成可以试玩和发布的网页游戏。创作者可以描述规则、上传图片并查看生成进度。游客可以直接游玩已发布游戏。

## 本地启动

准备一个阿里云 OSS Bucket 和支持图文输入、JSON 输出的 OpenAI 兼容模型。将 [.env.example](.env.example) 中所需变量注入运行环境，也可以复制到本地 `.env` 后填写。PlaySpark 上传的对象使用私有 ACL，浏览器通过资源网关加载游戏。Compose 负责启动 PostgreSQL、应用、Worker、资源网关和 Caddy。

```sh
docker compose config --quiet
docker compose up --build
```

打开 [应用首页](http://app.localhost:8080)。游戏内容由 `http://games.localhost:8080` 提供。初始化服务运行数据库迁移，并在 OSS 配置齐备后导入两份预置游戏。使用 Create 生成并发布第三个游戏，复现完整演示。

| 变量 | 用途 |
| --- | --- |
| `POSTGRES_PASSWORD` | Compose 内 PostgreSQL 的应用密码。 |
| `APP_ORIGIN`、`RUNTIME_ORIGIN` | 浏览器访问应用和游戏的来源，本地默认来源与 Caddy 配置一致。 |
| `PREVIEW_SECRET` | 应用生成短时预览链接的签名密钥。部署时通过运行环境提供随机值。 |
| `OSS_REGION`、`OSS_ENDPOINT`、`OSS_BUCKET` | 阿里云 OSS 地域、服务端访问地址和 Bucket。 |
| `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`、`OSS_SECURITY_TOKEN` | 本地 OSS 凭证。使用 STS 时填入临时令牌。 |
| `OSS_API_*`、`OSS_WORKER_*`、`OSS_RUNTIME_*` | 分角色授权的凭证。API 写入上传素材，Worker 读取素材并读写生成包，资源网关只读生成包。 |
| `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` | Worker 使用的模型 API 基础地址（例如带 `/v1` 路径）、模型名和密钥。 |
| `MODEL_WIRE_API` | 默认用 `chat_completions`。提供方使用 `/responses` 时填 `responses`。 |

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
