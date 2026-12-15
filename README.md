# PlaySpark

游念把游戏创意变成可以试玩和发布的网页游戏。创作者可以描述规则、上传图片并查看生成进度。游客可以直接游玩已发布游戏。

## 本地启动

准备一个阿里云 OSS 私有 Bucket 和支持图文输入、JSON 输出的 OpenAI 兼容模型。将 [.env.example](.env.example) 中所需变量注入运行环境，也可以复制到本地 `.env` 后填写。Compose 负责启动 PostgreSQL、应用、Worker、资源网关和 Caddy。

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
| `OSS_REGION`、`OSS_ENDPOINT`、`OSS_BUCKET` | 阿里云 OSS 地域、服务端访问地址和私有 Bucket。 |
| `OSS_ACCESS_KEY_ID`、`OSS_ACCESS_KEY_SECRET`、`OSS_SECURITY_TOKEN` | 本地 OSS 凭证。使用 STS 时填入临时令牌。 |
| `OSS_API_*`、`OSS_WORKER_*`、`OSS_RUNTIME_*` | 分角色授权的凭证。API 写入上传素材，Worker 读取素材并读写生成包，资源网关只读生成包。 |
| `MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` | Worker 使用的模型 API 基础地址（例如带 `/v1` 路径）、模型名和密钥。 |

## 本地游玩预览

此模式使用临时 SQLite 数据库和内存对象存储，提供两款已发布的示例游戏，可快速验证首页和游客游玩。

```powershell
cd frontend
npm ci
npm run build
cd ../backend
uv sync
uv run python -m scripts.preview
```

打开 [本地预览](http://127.0.0.1:4173)。按 Ctrl+C 停止预览，临时数据随之清理。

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
