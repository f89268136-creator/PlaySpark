# P0 数据模型

PostgreSQL 保存账号、会话、任务、游戏版本和发布状态。私有阿里云 OSS Bucket 保存图片、游戏包和资源文件。数据库保存 OSS 对象键和元数据，API 按访问权限生成游戏资源网关的 URL。业务接口见 [API.md](API.md)。

## 1. 实体关系

```mermaid
erDiagram
    USERS ||--o{ SESSIONS : has
    USERS ||--o{ ASSETS : owns
    USERS ||--o{ GAMES : owns
    GAMES ||--o{ GENERATION_JOBS : created_by
    GENERATION_JOBS ||--o{ JOB_ASSETS : references
    ASSETS ||--o{ JOB_ASSETS : attached_to
    GENERATION_JOBS ||--o{ JOB_EVENTS : records
    GAMES ||--o{ GAME_VERSIONS : contains
    GENERATION_JOBS o|--o| GAME_VERSIONS : produces
    GAMES ||--o| GAME_PUBLICATIONS : publishes
    GAME_VERSIONS ||--o| GAME_PUBLICATIONS : current_version
```

公开读取从 `game_publications` 进入。创作读取从会话定位用户，再按游戏或素材的所有者查找任务、版本和图片。一个游戏可以有多个版本，当前对外可见的版本最多一个。

## 2. 核心表

实体 ID 使用 `uuid`，时间使用 `timestamptz`。除标注可空字段外，核心字段均为非空。数据迁移由 Alembic 管理。

| 表 | 字段 | 约束与用途 |
| --- | --- | --- |
| `users` | `id`、`email_normalized`、`password_hash`、`display_name`、`username_normalized`、`created_at`、`last_login_at` | 标准化邮箱唯一，邮箱账号使用 Argon2id 哈希。设置用户名后，`display_name` 保存作者名，`username_normalized` 按归一化值唯一。旧账号可在登录后补设用户名。成功登录时写入 `last_login_at`。 |
| `sessions` | `id`、`user_id`、`token_hash`、`created_at`、`expires_at`、可空的 `revoked_at` | `token_hash` 唯一。会话 Cookie 的原始令牌由客户端持有。有效期内且未撤销的记录可以通过账号权限校验。 |
| `assets` | `id`、`owner_id`、`object_key`、`content_type`、`width`、`height`、`byte_size`、`sha256`、`created_at` | `owner_id` 指向用户。对象键唯一。上传校验和对象写入成功后创建记录。 |
| `games` | `id`、`owner_id`、`created_at`、`unpublished_at`、`deleted_at` | `owner_id` 指向用户。游戏是稳定的逻辑实体，卡片元数据随版本保存。下线时写入 `unpublished_at`，重新发布时清空。删除时写入 `deleted_at`，保留关联记录和私有 OSS 文件。 |
| `generation_jobs` | `id`、`game_id`、`owner_id`、`prompt`、`idempotency_key`、`request_hash`、`planned_version_id`、`status`、`current_stage`、`rework_round`、`last_event_seq`、`created_at`，以及可空的 `cover_asset_id`、`generation_options`、`lease_token`、`lease_expires_at`、`started_at`、`finished_at`、`error_code`、`error_message` | `(owner_id, idempotency_key)` 唯一。`planned_version_id` 唯一，用于定位本次任务上传的对象前缀。`(game_id, owner_id)` 引用游戏及其所有者。`cover_asset_id` 指向创作者选定的封面素材，空值使用开场截图。 |
| `job_assets` | `job_id`、`asset_id`、`position` | `(job_id, asset_id)` 为主键，同一任务内 `position` 唯一。创建任务时校验素材和任务创建者一致，保留输入顺序。无图片任务关联零条记录。 |
| `job_events` | `job_id`、`seq`、可空的 `agent_name`、`stage`、`outcome`、`message`、`occurred_at`、`rework_round`，以及可空的 `duration_ms`、`error_code` | `(job_id, seq)` 为主键。同一任务的序号在持有任务行锁时分配。记录审核结果、跳过原因、返工步骤和简短错误摘要。 |
| `game_versions` | `id`、`game_id`、`source_type`、可空的 `job_id`、`title`、`description`、`tags`、`instructions`、`cover_path`、`manifest_key`、`object_prefix`、`validated_at` | `source_type` 为 `generated` 或 `seed`。生成版本必须关联任务，同一任务最多一个就绪版本，版本属于任务对应的游戏。预置版本允许 `job_id` 为空。`cover_path` 是 manifest 中的相对路径。 |
| `game_publications` | `game_id`、`version_id`、`published_at` | `game_id` 为主键。`(game_id, version_id)` 引用对应游戏的就绪版本。没有发布记录的游戏为草稿。 |

### 关系约束和查询索引

| 关系或查询 | 约束与索引 |
| --- | --- |
| 任务归属 | `games` 的 `(id, owner_id)` 为唯一键，支撑任务的复合外键。 |
| 生成版本归属 | `generation_jobs` 的 `(id, game_id, planned_version_id)` 为唯一键，生成版本的 `(job_id, game_id, id)` 引用该唯一键。`game_versions.job_id` 唯一。 |
| 公开版本归属 | `game_versions` 的 `(game_id, id)` 为唯一键，支撑发布记录的复合外键。 |
| Worker 领取 | 在 `generation_jobs(created_at, id)` 建立 `status = 'pending'` 的部分索引。另以 `lease_expires_at` 索引运行中的超时任务。 |
| 任务刷新与首页 | 按 `job_events(job_id, seq)` 取步骤。按 `game_publications(published_at DESC, game_id ASC)` 取首页列表。 |

## 3. 写入顺序与失败处理

1. **上传图片**。先校验媒体类型、尺寸和体积，再写入 `uploads/{ownerId}/{assetId}/source`，最后保存素材行。发生部分失败时，用对象键核对数据库关联后处理残留对象。
2. **提交生成**。事务内保存游戏草稿、任务、素材关联和初始事件。请求哈希由校验后的创意和有序素材 ID 构成。同一创作者用相同幂等键与请求哈希重发时返回原任务。请求哈希冲突时返回 `409`。
3. **领取与推进**。Worker 在短事务中用 `SELECT … FOR UPDATE SKIP LOCKED` 领取待处理任务，写入租约后执行生成。更新步骤与最终结果时校验有效租约。Worker 中断导致租约过期时，将任务标记为失败并记录事件。
4. **保存结果**。候选游戏通过试玩检验后，写入 `games/{gameId}/{versionId}/` 和 manifest，并验证入口和资源可读。随后在一个事务中插入版本、追加完成事件、把任务标记为 `succeeded`。`versionId` 使用任务中的 `planned_version_id`，因此上传失败后也能定位对象前缀。
5. **发布游戏**。事务内锁定游戏行，检查创建者和就绪版本，再更新公开版本。重复发布同一版本保留已有发布时间。失败时保留原发布记录。已就绪版本的内容、素材和元数据保持不可变。

任务的正常状态为 `pending → running → succeeded`。只有输入审核命中红线时进入 `rejected`。输入审核不可用、生成故障或试玩检验返工耗尽后仍有阻碍交付的问题时进入 `failed`。就绪版本只在试玩检验通过后写入。失败或拒绝原因保存在 `error_code` 和 `error_message`，`current_stage` 指向终止阶段。

`generation_options` 在策划后写入 `musicEnabled`、`soundEffectsEnabled` 和 `animationEnabled`，供条件执行和返工复用。`rework_round` 从 `0` 开始，每次质量回派时递增。创建页面在同一数据库快照中读取任务状态和步骤，终态包含最终事件。并行及跳过的资源步骤都写入 `job_events`。

## 4. 接口读取与权限边界

| 调用 | 查询来源 |
| --- | --- |
| Auth 查询会话 | `sessions → users`。从会话还原当前用户身份。 |
| Home 游戏流 | `game_publications → game_versions → games → users`，只投影公开卡片字段。 |
| Play 当前版本 | 按 `game_id` 读取同一份发布记录和游戏版本，用版本的 manifest 入口生成公开资源 URL。 |
| Create 任务进度 | 从当前用户的 `generation_jobs` 读取状态，按 `seq` 关联 `job_events`。成功后通过 `job_id` 找到就绪版本。 |
| Create 预览与发布 | 校验游戏的 `owner_id`，并检查版本归属。预览签名只授权一个版本的资源路径。 |
| 维护者排障 | 用任务 ID 关联 `generation_jobs`、`job_events` 与对象键。已发布游戏通过游戏 ID 和版本 ID 查发布记录和网关日志。 |

游戏文件和图片正文保存在阿里云 OSS。OSS 访问凭证由运行环境提供。Play 加载事件写入结构化服务日志，P0 通过游戏与版本 ID 关联排障。

## 5. P1 OAuth 数据设计

Google 和 GitHub 账号绑定沿用技术方案中的 `oauth_accounts` 设计。字段包括 `user_id`、`provider`、`provider_user_id` 和 `created_at`，`(provider, provider_user_id)` 唯一。P1 接入时再迁移该表，并允许纯 OAuth 账号的 `password_hash` 为空。回调与绑定策略见 [技术设计](TECHNICAL_DESIGN.md#google-与-github-oauth)。
