# PlaySpark 登录接口设计

邮箱注册使用一次性验证码确认邮箱归属，注册后使用邮箱和密码登录。P1 已实现 GitHub 授权登录及主动绑定，由部署者配置 OAuth App 后启用。Google 保留设计。[现有 Auth 接口](API.md#3-auth-账号与会话) · [产品需求](PRD.md#auth-登录与注册)

## 1. 现有邮箱登录与会话

| 方法与路径 | 请求 | 成功结果 | 主要错误 |
| --- | --- | --- | --- |
| `POST /api/v1/auth/email/verification` | JSON `{ email }` | `202`，通过部署者配置的 SMTP 发送注册验证码，返回有效期和重发间隔。 | `409 EMAIL_IN_USE`、`429 EMAIL_CODE_RATE_LIMITED`、`503 EMAIL_DELIVERY_UNAVAILABLE` |
| `POST /api/v1/auth/register` | JSON `{ email, password, code }` | `201` 和 `{ user }`。校验验证码并创建账号，前端进入登录页。 | `409 EMAIL_IN_USE`、`422 EMAIL_CODE_INVALID` |
| `POST /api/v1/auth/login` | JSON `{ email, password }` | `200` 和 `{ user }`，设置 `playspark_session` Cookie。 | `401 INVALID_CREDENTIALS` |
| `GET /api/v1/auth/session` | 可选会话 Cookie | `200` 和 `{ authenticated, user }`。会话失效时返回 `false` 和 `null`。 | — |
| `POST /api/v1/auth/logout` | 会话 Cookie | `204`。撤销当前会话并清除 Cookie。 | `401 AUTH_REQUIRED` |

第三方登录成功后复用现有 `sessions` 表和 `playspark_session` Cookie，并更新 `users.last_login_at`。Cookie 使用 `HttpOnly`、`SameSite=Lax`，HTTPS 环境启用 `Secure`。浏览器刷新后通过 `/auth/session` 恢复登录，Create 按该会话判定访问权限。[会话实现](../backend/app/api/auth.py)

验证码为 6 位数字，10 分钟有效，60 秒后可重发，输错 5 次需要获取新验证码。重发后使用新验证码，注册成功后消费验证码并记录验证时间。验证只发生在新账号注册流程。部署配置见 [README](../README.md)。

## 2. Google 与 GitHub 接口

`provider` 接受 `google` 或 `github`，其他值返回 `404 RESOURCE_NOT_FOUND`。

| 方法与路径 | 调用方与输入 | 响应 |
| --- | --- | --- |
| `GET /api/v1/auth/oauth/{provider}/start` | 登录页通过浏览器跳转访问。可传站内 `returnTo`。 | `302` 跳转到提供方授权页，设置短期授权流程 Cookie。 |
| `POST /api/v1/auth/oauth/{provider}/link/start` | 已登录用户在账号设置中选择绑定。携带会话 Cookie，并通过同源检查。 | `200` 和 `{ authorizationUrl }`，设置短期授权流程 Cookie。前端将浏览器导航到该地址。 |
| `GET /api/v1/auth/oauth/{provider}/callback` | 提供方将浏览器带回。成功时传 `code`、`state`，授权失败时传 `error`、`state`。 | `303` 跳回站内。登录成功时设置 PlaySpark 会话，绑定成功时回到账号设置。失败时在预先指定的站内页面显示对应错误。 |

`returnTo` 使用站内路径白名单，允许首页、我的收藏、游戏详情和 Create 路径及其受支持的 `jobId` 参数。登录回调从服务端保存的授权记录读取目标，缺省时回首页。绑定固定回到账号设置，GitHub 通过授权记录中的发起会话 ID 区分绑定与登录。应用按 `GET /api/v1/auth/oauth/providers` 的结果显示已启用的入口。

```mermaid
sequenceDiagram
    actor U as 用户
    participant B as 浏览器
    participant A as PlaySpark API
    participant P as Google 或 GitHub
    participant D as PostgreSQL
    U->>B: 点击第三方登录或绑定账号
    B->>A: 发起授权
    A->>D: 保存一次性授权记录
    A-->>B: 返回授权地址和短期 Cookie
    B->>P: 授权请求
    P-->>B: 返回授权码和 state
    B->>A: 访问回调
    A->>D: 校验并原子消费授权记录
    A->>P: 交换授权码并验证身份
    P-->>A: 返回第三方身份
    A->>D: 查找或创建本地账号并写入会话，或写入绑定
    A-->>B: 303 跳回站内页面
```

## 3. 提供方身份校验

| 项目 | Google | GitHub |
| --- | --- | --- |
| 授权地址 | `https://accounts.google.com/o/oauth2/v2/auth` | `https://github.com/login/oauth/authorize` |
| 授权码交换地址 | `https://oauth2.googleapis.com/token` | `https://github.com/login/oauth/access_token` |
| 申请范围 | `openid email profile` | `user:email` |
| 验证方式 | 使用 Google 公钥校验 ID Token 签名，检查 `iss`、`aud`、`exp` 和 `nonce`。 | 服务端使用访问令牌调用 `GET /user`，需要确定新账号邮箱时再调用 `GET /user/emails`。 |
| 稳定的第三方账号 ID | 使用 `sub`。 | 使用 `/user` 返回的数字 `id`，以字符串保存。 |
| 首次创建账号的邮箱 | 仅使用 `email_verified` 为真的邮箱。 | 选取 `primary` 和 `verified` 均为真的邮箱。 |

两家提供方均使用 S256 PKCE。服务端保存 `code_verifier`，授权请求发送 `code_challenge`，交换授权码时使用同一次流程的校验值。Google 另外生成并验证 OIDC `nonce`。ID Token 和 GitHub 访问令牌用于本次身份读取，PlaySpark 对浏览器只签发自己的会话 Cookie。[Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) · [GitHub OAuth 授权](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps)

## 4. 账号与数据写入

| 回调结果 | 处理方式 |
| --- | --- |
| 第三方身份已有绑定 | 按 `(provider, provider_user_id)` 查询本地 `user_id` 并登录。作品和发布记录继续归属该 `user_id`。 |
| 首次授权，已验证邮箱可注册 | 规范化邮箱，在同一事务中创建 `users`、`oauth_accounts` 和应用会话。首次登录可复用设置用户名页面。纯第三方账号允许 `password_hash` 为空，邮箱密码登录需按现有 `INVALID_CREDENTIALS` 处理这类账号。 |
| 首次授权，已验证邮箱与本地账号重复 | 回登录页并提示用户使用已有方式登录，再从账号设置发起绑定。 |
| 首次授权，缺少已验证邮箱 | 提示用户在提供方补齐已验证邮箱后再登录，已有 PlaySpark 账号也可从账号设置发起绑定。 |
| 从账号设置发起绑定 | 回调时重新验证发起绑定的 PlaySpark 会话。若同一第三方身份已绑定到当前用户，按成功处理。已绑定到其他用户时返回冲突提示。 |

| 数据表 | 关键字段与约束 |
| --- | --- |
| `oauth_accounts` | `user_id`、`provider`、`provider_user_id`、`created_at`。`(provider, provider_user_id)` 唯一，`user_id` 引用 `users.id`。 |
| `oauth_flows` | 保存 `state` 的摘要、浏览器流程标识的摘要、`provider`、`intent`、`return_to`、`code_verifier`、Google `nonce`、可空的发起会话 ID，以及 `expires_at` 和 `consumed_at`。`state` 摘要唯一。 |

授权流程建议默认有效 10 分钟。回调须同时匹配提供方、浏览器短期 Cookie 和授权记录，并原子消费记录。同一个回调只能使用一次。账号创建或绑定遇到并发请求时，以数据库唯一约束为准，回滚冲突事务后按实际绑定结果响应。[现有数据模型](DATA_MODEL.md#5-p1-oauth-数据设计)

## 5. 错误、配置和验收

回调失败时使用 `303` 返回登录页或已确认的账号设置页，带固定的 `authError`，由前端展示提示。发起绑定等同源 API 仍使用 `{ code, message, requestId }` 错误结构。

| 错误码 | 触发场景 |
| --- | --- |
| `OAUTH_CANCELLED` | 用户取消授权。 |
| `OAUTH_INVALID_STATE` | `state`、流程 Cookie 或提供方不匹配，或授权记录已过期、已使用。 |
| `OAUTH_PROVIDER_ERROR` | 授权码交换失败或提供方身份校验失败。 |
| `OAUTH_EMAIL_REQUIRED` | 新用户授权成功但缺少已验证邮箱。 |
| `OAUTH_LINK_REQUIRED` | 已验证邮箱与现有账号重复，需登录后发起绑定。 |
| `OAUTH_ALREADY_LINKED` | 第三方身份已绑定其他本地账号。 |
| `AUTH_REQUIRED` | 发起绑定时未登录，或回调时发起绑定的会话已失效。 |

Google 和 GitHub 分别登记精确的站点回调地址。后端按环境注入 `GOOGLE_OAUTH_CLIENT_ID`、`GOOGLE_OAUTH_CLIENT_SECRET`、`GITHUB_OAUTH_CLIENT_ID`、`GITHUB_OAUTH_CLIENT_SECRET`。授权和回调响应使用 `Cache-Control: no-store`。排障日志记录 `requestId`、提供方、操作结果和错误码，省略回调查询参数、令牌和密钥。[工程规则](rule.md)

- Google 与 GitHub 各验证一次首次注册和重复登录。重复登录读取同一个账号及作品。
- 验证同邮箱冲突后可以通过已有方式登录并绑定，以及同一第三方身份无法绑定两个账号。
- 验证取消授权、授权过期、重复回调、浏览器流程 Cookie 不匹配、绑定期间退出以及回调失败时的页面反馈。
- 验证从 Create 发起登录后可以返回原页面。刷新可恢复会话，退出后再次打开 Create 需要登录。
