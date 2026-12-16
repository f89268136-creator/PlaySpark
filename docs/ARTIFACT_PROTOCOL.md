# PlaySpark P0 远端游戏产物协议

| 对象或字段 | 协议 |
| --- | --- |
| 上传素材 | `uploads/{ownerId}/{assetId}/source`，校验并转码为 PNG。 |
| 版本目录 | `games/{gameId}/{versionId}/`，该前缀写入 `game_versions.object_prefix`。 |
| 资源清单 | 新游戏包写入 `manifest.json`。网关通过 `game_versions.manifest_key` 定位清单，兼容已有记录中的实际对象键。 |
| `schemaVersion`、`gameId`、`versionId` | 当前打包使用版本号 `1`。加载时核对清单中的游戏和版本与数据库记录一致。 |
| `entry` | 当前游戏包使用 `opening.html`，负责展示玩法并进入 `play.html`。历史包可使用 `start.html` 或 `index.html`。 |
| `files` | 每个条目包含相对路径 `path`、媒体类型 `contentType`、字节数 `byteSize` 和 SHA-256。资源最多 64 项，单项最多 12,000,000 字节。 |
| 游戏与封面 | `play.html` 加载 `game.js` 和初始化脚本。资源位于 `assets/`，封面默认取首次操作前的真实游戏画面，可使用审核通过的自定义封面。 |

公开路径为 `GET /public/{gameId}/{versionId}/{path}`，供游客、已登录用户和首页封面使用。网关先验证当前发布记录，再按清单读取对象并校验读取到的文件长度和摘要。公开资源支持 `ETag` 条件请求，下线或删除后旧链接返回 `404`。创作者预览使用 `GET /preview/{ticket}/{versionId}/{path}`，凭证绑定版本且有效期为 15 分钟，响应使用 `Cache-Control: private, no-store`。[清单实现](../backend/app/runtime/manifest.py) · [资源网关](../backend/app/runtime/main.py) · [凭证实现](../backend/app/runtime/tickets.py)
