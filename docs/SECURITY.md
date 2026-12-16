# PlaySpark P0 安全方案

| 边界 | 当前实现 |
| --- | --- |
| 账号和会话 | Argon2id 保存密码哈希。会话使用随机令牌，PostgreSQL 只保存令牌哈希。应用 Cookie 使用 `HttpOnly`、`SameSite=Lax`，HTTPS 下启用 `Secure`。退出撤销会话，受保护写接口检查来源与所有权。 |
| 图片和提示词 | API 对 PNG、JPEG、WebP 做实际解码、像素数和字节上限检查，重新编码后写入私有 OSS。模型侧把创意和素材当作不可信输入，用节点职责、内容规则和结构化输出约束。输入审核和试玩复检分阶段执行。 |
| 用户浏览器中的生成代码 | 游戏使用独立来源和 `iframe sandbox="allow-scripts"`。CSP 约束脚本、图片和音频来源，限制嵌入方并关闭网络连接及表单提交。主页面校验 iframe 消息的来源与类型。 |
| Worker 试玩 | Chromium 使用独立上下文。Playwright 只响应候选包内声明的测试资源，其余网络请求中止，并禁用下载和 Service Worker。浏览器进程只接收必要的系统环境变量。 |
| OSS 与密钥 | 对象使用私有 ACL，浏览器走资源网关。部署可按 API、Worker、网关分别配置 RAM 凭证。模型密钥仅注入 Worker，应用日志记录对象键和错误码等排障字段。 |

对应实现见 [账号接口](../backend/app/api/auth.py)、[图片与创作接口](../backend/app/api/create.py)、[模型适配](../backend/app/agents/model.py)、[游戏 iframe](../frontend/src/features/play/GameFrame.tsx) 和 [OSS 适配](../backend/app/storage/oss.py)。
