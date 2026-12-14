---
name: xiami-ma-wechat-mp
description: 虾米码公众号连接器的使用说明：管理公众号草稿箱（存草稿、列草稿、改草稿、删草稿、上传素材）、查询公众号后台数据（粉丝、图文阅读、消息等）。只建草稿，绝不群发。用户提到公众号草稿、公众号文章、粉丝增长、阅读量、后台数据时使用。
---

# 虾米码公众号连接器

用你自己的公众号 AppID/AppSecret 调用微信官方 API：**只建草稿，绝不群发或发布**。凭证经 HTTPS 发给服务端内存使用，不落盘。

## 授权

首次使用点连接器的「连接」，填 AppID 和 AppSecret（公众号后台 → 设置与开发 → 基本配置）。若提示 `40164`，需把本服务的固定出口 IP 加入公众号接口 IP 白名单；密钥被冻结需先在后台解冻。用 `wmp_check_connection` 验证连通。

## 工具（10 个）

| 工具 | 用途 |
|---|---|
| `wmp_check_connection` | 探路：授权是否生效、token 是否可用（不返回明文） |
| `wmp_draft_add` | 存草稿（单篇简写或 articles 完整透传） |
| `wmp_draft_list` | 草稿箱列表（分页） |
| `wmp_draft_get` | 按 media_id 取草稿完整内容 |
| `wmp_draft_update` | 改某篇草稿（media_id + index + article） |
| `wmp_draft_delete` | 删草稿（不可撤销） |
| `wmp_draft_count` | 草稿总数 |
| `wmp_upload_content_image` | 上传正文图，返回微信 URL |
| `wmp_add_material` | 上传永久图片素材，返回 media_id（作封面） |
| `wmp_datacube_query` | 后台数据统计（19 种指标） |

## 图片怎么传（云端服务读不到本机文件）

上传工具**不接受本机路径**，必须用：

| 传法 | 说明 |
|---|---|
| `image_base64` | 图片 base64，可带 `data:image/png;base64,` 前缀 |
| `image_url` | 公网 https 图片地址，服务端自行下载 |

取 base64：`[Convert]::ToBase64String([IO.File]::ReadAllBytes("图片.png"))`（PowerShell）或 `base64 -i 图片.png | tr -d '\n'`（macOS/Linux）。

**推荐**：正文图直接以 dataURL 写进草稿 HTML 的 `<img src="data:image/png;base64,...">`，但注意云端版**不会**自动替换 dataURL——请先用 `wmp_upload_content_image` 拿到微信 URL，再写进 content，否则微信会过滤外部/内嵌图片。

封面：`wmp_add_material` 拿 `media_id`，作为图文草稿的 `thumb_media_id`；图片消息用 `image_media_ids`。

## 存草稿

```json
{"title":"标题","content":"<p>正文，图片用 wmp_upload_content_image 返回的 URL</p>","thumb_media_id":"封面素材media_id"}
```

图片消息：`article_type: "newspic"` + `image_media_ids: ["media_id1", ...]`（1–20 张，首张为封面）。多图文用 `articles` 数组完整透传微信字段。

## 后台数据

`wmp_datacube_query` 的 `endpoint` 可选：
`user_summary` / `user_cumulate` / `article_summary` / `article_total` / `user_read` / `user_share` / `user_read_hour` / `user_share_hour` / `article_read` / `article_share` / `biz_summary` / `article_total_detail` / `message_upstream` / `message_upstream_hour` / `message_upstream_week` / `message_upstream_month` / `message_dist` / `message_dist_week` / `message_dist_month`。

传 `begin_date`、`end_date`（YYYY-MM-DD）。跨度超接口单次限制时默认自动分段并合并 `list`。数据每日 8 点后更新，最新到前一日；`article_read` 仅单日且从 2025-11-01 起。

## 安全约定

- 只建草稿。任何"发布 / 群发"请求都明确拒绝，并说明本连接器只存草稿。
- 删除草稿、修改草稿属于写操作，执行前先向用户确认 media_id 与动作。
- 错误里若含 `40164` 提示检查 IP 白名单；`40013`/`40125` 提示检查 AppID/AppSecret；授权失效提示用户重新连接。
