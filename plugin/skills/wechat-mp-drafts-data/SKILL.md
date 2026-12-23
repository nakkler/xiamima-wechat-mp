---
name: wechat-mp-drafts-data
description: 当用户要操作微信公众号草稿箱（写文章存草稿、查看/修改/删除草稿、上传封面或正文图片），或查询公众号后台数据（粉丝增减、累计粉丝、图文阅读与分享、发表内容数据、消息数据）时使用。典型说法：「把这篇文章存到公众号草稿箱」「看看草稿箱里有什么」「查一下最近 7 天粉丝增长」「公众号阅读量怎么样」。
---

# 微信公众号草稿与后台数据

依赖连接器：**wechat-mp（虾米码公众号连接器）**，工具名前缀为 `mcp__wechat-mp__`。所有调用均直接走微信官方 API，不经过第三方中转。

## 1. 授权检查（每次任务开始先做）

调用 `wmp_check_connection`。如果结果里出现「需要授权」，**立即停止重试**，告知用户：
1. 在连接器授权表单填写公众号 AppID 和 AppSecret；
2. 把本机公网 IP 加入公众号后台的「接口 IP 白名单」；
3. 若 AppSecret 被冻结，先在后台解冻。

不要把 AppSecret、access_token 写进回复或文件。

## 2. 存草稿（最常用）

标准流程：

1. 正文里若有图片：先调用 `wmp_upload_content_image` 上传本地图片，把返回的微信 URL 写进正文 HTML。外部图片链接会被微信过滤，不要直接写本地路径或第三方图床地址。
2. 图文消息的封面：调用 `wmp_add_material` 上传本地图片，得到 `media_id`，作为 `thumb_media_id`。
3. 调用 `wmp_draft_add`：
   - 单篇图文：传 `title`、`content`、`thumb_media_id`，可选 `author`、`digest`、`content_source_url`、`need_open_comment`、`only_fans_can_comment`。
   - 多图文或图片消息：传 `articles` 数组，字段按微信官方结构原样填写；图片消息 `article_type=newspic` 时必须带 `image_info.image_list`（最多 20 张）。
4. 成功后向用户报告 `media_id`，并明确说明：**内容只进入草稿箱，没有群发/发布**；需要发布请到公众号后台操作或另行确认。

写作时遵守：标题不超过 32 字、作者不超过 16 字、摘要不超过 120 字、正文 HTML 少于 2 万字符。

## 3. 查看与管理草稿

- 列表：`wmp_draft_list`（`offset`、`count` 1-20、`no_content`）；先看总数再分页。
- 详情：`wmp_draft_get`（`media_id`），返回完整正文 HTML。
- 数量：`wmp_draft_count`。
- 修改：`wmp_draft_update`（`media_id` + `index` + `article`）。**写操作，执行前先 `wmp_draft_get` 确认原文并向用户确认修改内容。**
- 删除：`wmp_draft_delete`（`media_id`）。**不可撤销，必须先向用户确认具体 media_id 和标题，得到明确同意后再调用。**

## 4. 查询后台数据

用 `wmp_datacube_query`，参数：`endpoint` + `begin_date` + `end_date`（YYYY-MM-DD）。常用 endpoint：

| 需求 | endpoint |
|---|---|
| 粉丝增减（按渠道） | `user_summary` |
| 累计粉丝 | `user_cumulate` |
| 图文阅读/转发概况 | `user_read` / `user_share` |
| 图文群发每日/总数据 | `article_summary` / `article_total` |
| 发表内容每日阅读/分享 | `article_read` / `article_share` |
| 发表内容概况/明细 | `biz_summary` / `article_total_detail` |
| 消息概况与分时 | `message_upstream` / `message_upstream_hour` |
| 消息用户分布 | `message_dist` / `message_dist_week` / `message_dist_month` |

要点：
- 微信限制单次查询跨度：多数接口 7 天，小时/发表内容每日数据仅 1 天。跨度超时工具会自动分段查询并合并 `list`（`auto_split=true`，默认）。
- 数据通常次日 8 点后更新，最晚只能查到**昨天**；`article_read` 仅有 2025-11-01 之后的数据。
- 统计接口仅对**已认证**公众号开放；返回空 `list` 表示当天无指标变化或尚未生成。
- 回答用户时把原始数字汇总成结论（净增粉丝 = new_user - cancel_user、阅读人数、环比等），并注明数据日期区间。

## 5. 常见报错处理

| 错误 | 处理 |
|---|---|
| 40164 IP 不在白名单 | 告知用户把本机公网 IP 加入公众号接口 IP 白名单，不要反复重试 |
| 40001 / 40125 / 40243 | AppSecret 错误或已冻结，请用户核对/解冻后重新授权 |
| 61500 / 61501 | 日期格式或跨度错误，按上表调整日期 |
| 61503 | 数据尚未生成，建议次日 8 点后再查 |
| 45009 | 当日 API 调用额度用尽，停止重试并告知用户 |

实现细节见连接器包内 `README.md`。
