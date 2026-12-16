# PlaySpark 接口文档

接口按 Auth、Home、Play 和 Create 分组，统一使用 `/api/v1` 前缀。每个接口路径对应一个调用目的。游戏文件由独立的游戏资源网关提供。产品范围与数据约束见 [PRD.md](PRD.md) 和 [DATA_MODEL.md](DATA_MODEL.md)。

## 1. 访问权限

| 功能 | 未登录游客 | 已登录用户 |
| --- | --- | --- |
| 首页浏览 | 可查看已发布游戏。 | 使用同一个公开接口。 |
| 游玩与加载事件 | 可直接打开已发布游戏、获取游戏文件和上报加载结果。 | 使用同一套公开接口。 |
| 创作 | 进入注册或登录页，Create API 返回 `401 AUTH_REQUIRED`。 | 可上传图片、创建并查询自己的任务、预览和发布自己的游戏。 |

前端用会话查询决定是否展示 Create 页面。后端在每个 Create 接口校验会话，并从会话确定创作者。对其他用户的素材、任务、游戏或草稿版本返回 `404 RESOURCE_NOT_FOUND`。公开接口以发布记录为准，登录状态对公开结果无影响。

## 2. 通用契约

- 前端同源请求应用 API。会话通过主机专属的 `HttpOnly` Cookie 传递。浏览器发送的账号和创作写请求须通过同源检查。会话查询和 Create 响应使用 `Cache-Control: no-store`。
- JSON 使用 camelCase，标识为 UUID 字符串，时间使用 UTC 的 ISO 8601 格式。成功响应直接返回约定的对象，`204 No Content` 响应体为空。
- 应用 API 错误统一返回 `{ "code": "AUTH_REQUIRED", "message": "请先登录", "requestId": "req_123" }`。业务错误码供前端分支处理，用户界面展示 `message`。服务端响应带 `X-Request-ID` 供日志关联。
- `422 VALIDATION_ERROR` 用于字段校验失败，`403 ORIGIN_NOT_ALLOWED` 用于同源检查失败，`429 RATE_LIMITED` 用于触发频率限制，`503 SERVICE_UNAVAILABLE` 用于依赖暂时不可用。

## 3. Auth 账号与会话

| 方法与路径 | 页面调用 | 输入 | 成功响应 | 主要错误 |
| --- | --- | --- | --- | --- |
| `POST /api/v1/auth/email/verification` | 向待注册邮箱发送验证码 | `email` | `202`，返回有效期和重发间隔。 | `409 EMAIL_IN_USE`、`429 EMAIL_CODE_RATE_LIMITED`、`503 EMAIL_DELIVERY_UNAVAILABLE` |
| `POST /api/v1/auth/register` | 注册表单提交 | `email`、`password`、`code` | `201`，邮箱验证通过后写入账号，前端转到登录页。 | `409 EMAIL_IN_USE`、`422 EMAIL_CODE_INVALID` |
| `POST /api/v1/auth/login` | 登录表单提交 | `email`、`password` | `200`，返回 `user` 并设置会话 Cookie。 | `401 INVALID_CREDENTIALS` |
| `POST /api/v1/auth/logout` | 登录用户点击退出 | 会话 Cookie | `204`，撤销当前会话并清除 Cookie。 | `401 AUTH_REQUIRED` |
| `GET /api/v1/auth/session` | 应用恢复登录态，Create 路由判断权限 | 可选会话 Cookie | `200`。有效会话返回 `{authenticated: true, user: User}`，游客、过期或已撤销会话返回 `{authenticated: false, user: null}`。 | — |
| `PUT /api/v1/auth/profile/username` | 登录后设置用户名 | 会话 Cookie 和 JSON `{ username }` | `200`，返回更新后的 `user`。 | `401 AUTH_REQUIRED`、`409 USERNAME_IN_USE`、`422 INVALID_USERNAME` |

`User` 包含 `id`、`email`、`displayName`、可空的 `username`，供当前用户的登录界面使用。邮箱和密码用于登录，登录成功时保存新会话及最近登录时间。用户名支持 2–24 个文字、数字、下划线或连字符。按 Unicode NFKC 和大小写折叠后的值判断唯一性。Home 和 Play 通过 `displayName` 展示公开作者名。

### GitHub OAuth

| 方法与路径 | 作用 | 权限 |
| --- | --- | --- |
| `GET /api/v1/auth/oauth/providers` | 返回已启用的提供方，供登录页与账号页显示入口。 | 公开 |
| `GET /api/v1/auth/oauth/github/start` | 创建短期授权流程并返回 `302`。 | 公开，须已配置 GitHub |
| `POST /api/v1/auth/oauth/github/link/start` | 为当前会话创建绑定流程，返回 `authorizationUrl`。 | 登录且同源 |
| `GET /api/v1/auth/oauth/github/callback` | 消费一次性授权流程，创建会话或绑定，并返回 `303`。 | 校验授权状态与流程 Cookie |

完整的授权流程、错误码和提供方配置见 [登录接口设计](AUTH_API_DESIGN.md)。

## 4. Home 已发布游戏流

| 方法与路径 | 页面调用 | 输入 | 成功响应 | 权限 |
| --- | --- | --- | --- | --- |
| `GET /api/v1/home/games` | Home 首次进入与刷新游戏流 | — | `200`，返回 `{ items: GameCard[] }`，按 `publishedAt` 倒序排列，时间相同按 `gameId` 排序。空结果为 `items: []`。 | 公开 |
| `GET /api/v1/home/games/{gameId}` | 打开独立详情页 | `gameId` | `200`，返回卡片数据及当前账号的 `liked`、`favorited`。 | 公开，未发布返回 `404` |
| `GET /api/v1/home/favorites` | 切换「我的收藏」 | 会话 Cookie | `200`，返回当前账号收藏且已发布的游戏卡片。 | 登录 |
| `PUT /api/v1/home/games/{gameId}/like` | 点赞或取消 | `{ enabled: boolean }` | `204`，可重复设置同一状态。 | 登录，未发布返回 `404` |
| `PUT /api/v1/home/games/{gameId}/favorite` | 收藏或取消 | `{ enabled: boolean }` | `204`，可重复设置同一状态。 | 登录，未发布返回 `404` |

`GameCard` 包含 `gameId`、`title`、`coverUrl`、`description`、`authorName`、`tags`、`publishedAt`、`likeCount`、`playCount` 及当前账号的 `liked`、`favorited`。游客读取时两个状态均为 `false`。首页卡片、详情和游玩页共用点赞与收藏接口。带账号状态的响应使用 `Cache-Control: private, no-store`。

## 5. Play 游玩与加载事件

| 方法与路径 | 页面调用 | 输入 | 成功响应 | 主要错误 |
| --- | --- | --- | --- | --- |
| `GET /api/v1/play/games/{gameId}` | Play 进入页面、直接打开链接或加载失败后重新取当前版本 | `gameId` | `200`，返回 `PlayGame`。 | `404 GAME_NOT_PUBLISHED` |
| `POST /api/v1/play/games/{gameId}/events` | Play 上报加载或初始化结果 | `gameId` 和 `PlayEvent` | `204`，写入结构化服务日志。 | `422 VALIDATION_ERROR`、`429 RATE_LIMITED` |

两个接口对游客和登录用户开放。游戏不存在或尚未发布时，Play 查询均返回 `404 GAME_NOT_PUBLISHED`。`PlayGame` 由 `GameCard` 加上 `versionId`、`instructions`、`entryUrl` 组成，前端把 `entryUrl` 加载到隔离 iframe。重新开始直接重载游戏入口。版本切换导致入口失效时，前端重新查询 Play 接口获取当前版本。

`PlayEvent` 包含 `stage`（`resolve`、`download` 或 `initialize`）、`outcome`（`succeeded` 或 `failed`）、可空的 `versionId` 和 `attemptId`，以及失败时的 `errorCode`。前端有应用请求 ID 时可附带 `requestId`。解析游戏信息失败时，按 `gameId` 记录且 `versionId` 可为空。版本存在时服务端校验其归属，限制错误码和提交频率。

同源的成功初始化事件附带当前发布版本 ID 和 `attemptId` 时，后端为该游戏计数一次。重复提交同一个 `attemptId`、初始化失败或版本已下线时计数保持原值。

## 6. Create 创作者操作

| 方法与路径 | 页面调用 | 输入 | 成功响应 | 主要错误 |
| --- | --- | --- | --- | --- |
| `GET /api/v1/create/usage` | 查看资源与今日用量 | 会话 Cookie | `200`，返回 `dailyJobs`、`storageBytes`、`resetsAt` 和 `modelUsage`。 | `401 AUTH_REQUIRED` |
| `POST /api/v1/create/assets/images` | 在创意输入区选中图片后上传 | `multipart/form-data`，单个 `file` | `201`，返回 `assetId`、`contentType`、`width`、`height`。 | `409 STORAGE_QUOTA_EXCEEDED`、`413 IMAGE_TOO_LARGE`、`415 UNSUPPORTED_IMAGE` |
| `POST /api/v1/create/jobs` | 点击开始生成 | JSON `{ prompt, imageAssetIds, coverAssetId? }`，请求头 `Idempotency-Key` | `202`，返回 `{ jobId, status }`。首次提交为 `pending`。 | `404 RESOURCE_NOT_FOUND`、`409 IDEMPOTENCY_CONFLICT`、`429 JOB_QUOTA_EXCEEDED` |
| `GET /api/v1/create/jobs/{jobId}` | 创建任务后轮询或刷新页面后恢复进度 | `jobId` | `200`，返回 `JobSnapshot`，涵盖审核、生成、跳过、返工和结果。 | `404 RESOURCE_NOT_FOUND` |
| `GET /api/v1/create/games` | 打开 Create 或刷新「我的作品」 | 会话 Cookie | `200`，返回当前创作者的 `{ items: CreatorGame[] }`，按创建时间倒序。 | `401 AUTH_REQUIRED` |
| `POST /api/v1/create/games/{gameId}/versions/{versionId}/preview` | 点击试玩或更新失效的预览地址 | `gameId`、`versionId` | `200`，返回 `{ entryUrl, expiresAt, instructions }`。前端先展示该版本的玩法提示，再加载预览入口。 | `404 RESOURCE_NOT_FOUND`、`409 VERSION_NOT_READY` |
| `PUT /api/v1/create/games/{gameId}/publication` | 点击发布 | `gameId` 和 JSON `{ versionId }` | `200`，返回 `{ gameId, versionId, publishedAt }`。 | `404 RESOURCE_NOT_FOUND`、`409 VERSION_NOT_READY` |
| `POST /api/v1/create/games/{gameId}/unpublish` | 点击下线游戏 | `gameId` | `204`，撤下公开发布。创作者仍可试玩和重新发布。 | `401 AUTH_REQUIRED`、`404 RESOURCE_NOT_FOUND` |
| `DELETE /api/v1/create/games/{gameId}` | 创作者确认删除作品 | `gameId` | `204`，从作品列表移除游戏并撤下公开发布，已有试玩链接失效。 | `401 AUTH_REQUIRED`、`404 RESOURCE_NOT_FOUND` |

`imageAssetIds` 可以为空。使用图片时引用已完成上传且属于当前创作者的素材，图片用途写入 `prompt`。相同用户以同一 `Idempotency-Key` 重发相同请求时获得原任务，键相同而请求内容不同时返回 `409`。

`coverAssetId` 可引用当前创作者已上传的图片，随创意和参考图接受输入审核。留空时使用通过试玩检验的候选游戏在首次操作前的开场截图。首页和游玩页从发布版本读取同一张封面。

`CreatorGame` 包含 `gameId`、`jobId`、`title`、`status`、`createdAt` 和布尔值 `published`、`offline`。生成前使用创意摘要作为标题，完成后使用游戏标题。`published` 表示对应版本已公开发布，`offline` 表示游戏已下线。点击作品按 `jobId` 恢复详情。

`JobSnapshot` 字段如下。

| 字段 | 类型与语义 |
| --- | --- |
| `jobId` | 任务 ID。Create 路由保存为 `/create?jobId=…`，刷新后用于恢复。 |
| `status` | `pending`、`running`、`succeeded`、`failed` 或 `rejected`。只有输入审核命中红线时进入 `rejected`。试玩检验和返工期间为 `running`。 |
| `currentStage` | `queued`、`input_review`、`planning`、`assets`、`development`、`quality_review`、`rework`、`upload` 或 `completed`。`quality_review` 包括试玩、生成内容检查和创作者要求核对。 |
| `events` | 按 `seq` 升序返回关键步骤。字段包括 `seq`、可空的 `agentName`、`stage`、`outcome`、`message`、`occurredAt`、`reworkRound`、`durationMs` 和 `errorCode`，用于按 Agent 筛选并展示耗时和错误。 |
| `modelUsage` | 模型请求数 `calls`、返回完整 token 用量的次数 `reportedCalls`、计价次数 `pricedCalls`、已知的输入输出 token，以及按币种汇总的 `estimatedCosts`。金额使用十进制字符串。 |
| `result` | 成功时返回 `{ gameId, versionId }`，其余状态为 `null`。 |
| `failure` | `failed` 或 `rejected` 时返回 `{ code, message, stage }`，其余状态为 `null`。 |

终态响应包含最终步骤，前端收到 `succeeded`、`failed` 或 `rejected` 后停止轮询。输入审核命中红线使用 `CONTENT_POLICY_VIOLATION`，输入审核服务不可用时使用 `CONTENT_REVIEW_UNAVAILABLE`。试玩浏览器无法启动时使用 `INSPECTION_UNAVAILABLE`。试玩检验发现的问题写入步骤摘要，返工耗尽且问题仍阻碍交付时以 `QUALITY_CHECK_FAILED` 结束。拒绝和失败任务的 `result` 为 `null`。

预览只签发通过试玩检验、可读取的自有草稿版本。发布按游戏更新当前公开版本，重复发布同一个版本返回已有发布记录。成功后刷新 Home 的游戏流。

下线和删除仅由作品所有者操作，重复提交返回 `204`。两者都会使游戏从首页移除，使游客游玩地址和已缓存资源的条件请求返回 `404`。删除还会使创作任务详情和私有试玩地址返回 `404`，排队或运行中的任务结束并记录 `GAME_DELETED`。

## 7. 游戏资源网关

浏览器根据应用接口返回的入口加载游戏。入口 HTML 中的脚本、图片和音频使用相对路径，由同一个地址前缀读取。游戏资源网关用服务端凭证读取私有阿里云 OSS Bucket。

| 方法与路径 | 授权与来源 | 调用方 |
| --- | --- | --- |
| `GET /public/{gameId}/{versionId}/{path}` | 校验此版本为当前公开版本，按 manifest 从阿里云 OSS 读取入口或资源。 | Play iframe、Home 和 Play 封面。 |
| `GET /preview/{ticket}/{versionId}/{path}` | 校验应用签发的短时预览凭证与版本范围，按 manifest 从阿里云 OSS 读取入口或资源。 | Create 预览 iframe。 |

`path` 为 manifest 中允许的相对路径，可包含多级目录。公开版本失效、路径未列在 manifest、预览签名无效或已过期时返回 `404`。公开资源按当前发布版本检查访问权限，携带匹配的 `If-None-Match` 时返回 `304`。预览响应使用 `Cache-Control: private, no-store`。游戏资源网关按游戏与版本记录对象存储访问日志。
