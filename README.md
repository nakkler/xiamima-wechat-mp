# 虾米码公众号连接器

微信公众号连接器：把文章存进草稿箱、管理草稿与素材，并查询公众号后台数据统计。全部调用直连微信官方 API（`https://api.weixin.qq.com`）。

## 组件

| 类型 | 名称 | 说明 |
|---|---|---|
| 连接器 | `wechat-mp` | 本地 stdio MCP 服务，由 `server.py` 实现，零第三方依赖 |
| 技能 | `wechat-mp-drafts-data` | 教助手完成存草稿、查草稿、查数据等任务 |

`server.py` 使用 Python 3.8+ 标准库实现 MCP JSON-RPC，本机需安装 Python 并在 `PATH` 中可用（`python --version` 可验证）。无需 npm 包。

## 首次使用

1. 在公众号后台「设置与开发 → 基本配置」获取 AppID 和 AppSecret。
2. 把运行 WorkBuddy 的机器公网 IP 加入「接口 IP 白名单」；AppSecret 若被冻结需先解冻。
3. 首次调用连接器时，在授权表单填写 AppID 和 AppSecret。凭证由 WorkBuddy 本机加密保存，通过环境变量注入 MCP 进程，不会写入插件包。
4. 调用 `wmp_check_connection` 验证连通性。

> 数据统计（datacube）接口仅对已认证公众号开放；草稿相关接口公众号/服务号均可调用。

## 工具清单

| 工具 | 用途 |
|---|---|
| `wmp_check_connection` | 检查授权与 token 状态（不回传 token 明文） |
| `wmp_upload_content_image` | 上传正文图片，返回可写入 HTML 的微信图片 URL |
| `wmp_add_material` | 上传永久图片素材，返回 media_id（封面/图片消息用） |
| `wmp_draft_add` | 新增草稿（支持单篇简写或 articles 完整透传） |
| `wmp_draft_list` | 分页列出草稿 |
| `wmp_draft_get` | 获取草稿完整内容 |
| `wmp_draft_update` | 更新草稿中的一篇文章（写操作，需确认） |
| `wmp_draft_delete` | 删除草稿（不可撤销，需确认） |
| `wmp_draft_count` | 草稿总数 |
| `wmp_datacube_query` | 查询 19 种后台数据指标，超跨度自动分段合并 |

## 实现说明

- 使用微信「稳定版 access_token」接口（`/cgi-bin/stable_token`），token 缓存到 `${PLUGIN_DATA}/token_cache.json`，有效期内复用；失效自动强刷重试一次。缓存文件只保存 access_token，不保存 AppSecret。
- token 缓存目录由 `WECHAT_MP_DATA_DIR` 指定，未设置时回退到 `~/.workbuddy/xiami-ma-wechat-mp`。
- 新增草稿时正文图片必须先经 `wmp_upload_content_image` 上传，否则微信会过滤外部图片链接；封面必须使用永久素材 media_id。
- 草稿接口：`/cgi-bin/draft/{add,batchget,get,update,delete,count}`；数据统计接口：`/datacube/*`。
- 本地进程连接器会进入更严格的插件审核；本插件仅访问微信官方 API，不含任何密钥或混淆逻辑。
- 图标为自动生成，可用同目录 `ai.workbuddy/assets/icon.svg` 替换（保持文件名即可）。
