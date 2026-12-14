#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信公众号 MCP 服务 —— 云端 streamable-http 版（虾米码公众号连接器）。

- 传输：MCP Streamable HTTP（POST /mcp，application/json 单条响应），并保留 stdio 兼容。
- 凭证：由 WorkBuddy 连接器把用户在授权表单填写的 AppID/AppSecret 注入到 HTTP 头
  X-WeChat-AppId / X-WeChat-AppSecret；每个请求独立上下文，access_token 按凭证哈希隔离缓存于内存。
- 图片：云端无法读取用户本地文件，上传工具改为接受 image_base64 / image_url。
- 仅使用 Python 标准库，监听 PORT 并绑定 0.0.0.0，可直接由沙箱托管。
"""

import base64
import contextvars
import datetime
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_BASE = "https://api.weixin.qq.com"
SERVER_NAME = "xiami-ma-wechat-mp"
SERVER_VERSION = "1.1.0"
TOKEN_ERROR_CODES = (40001, 40014, 42001)

# 每个 HTTP 请求独立的凭证上下文
_req_appid = contextvars.ContextVar("wmp_appid", default="")
_req_secret = contextvars.ContextVar("wmp_secret", default="")


class ToolError(Exception):
    pass


class NeedAuthError(ToolError):
    pass


class WechatError(ToolError):
    def __init__(self, code, message, path=""):
        self.code = code
        self.message = message
        self.path = path
        super().__init__("微信接口返回错误 errcode=%s errmsg=%s%s" % (
            code, message, (" （接口：%s）" % path) if path else ""))


def log(message):
    sys.stderr.write("[%s] %s\n" % (SERVER_NAME, message))
    sys.stderr.flush()


def send_jsonrpc(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def text_result(data, is_error=False):
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    result = {"content": [{"type": "text", "text": text}]}
    if is_error:
        result["isError"] = True
    return result


def http_request(method, url, body=None, headers=None, timeout=30):
    data = None
    all_headers = {"User-Agent": "xiami-ma-wechat-mp/1.1"}
    if headers:
        all_headers.update(headers)
    if body is not None:
        if isinstance(body, bytes):
            data = body
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            all_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    request = urllib.request.Request(url, data=data, headers=all_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise ToolError("HTTP %s 请求失败（%s）：%s" % (method, exc.code, detail))
    except urllib.error.URLError as exc:
        raise ToolError("无法连接微信接口（%s）。可能是服务器网络问题，或服务器出口 IP 未加入公众号接口 IP 白名单（微信 errcode 40164）。" % exc.reason)
    try:
        return json.loads(raw)
    except ValueError:
        raise ToolError("微信接口返回的不是合法 JSON：%s" % raw[:500])


def credentials():
    appid = (_req_appid.get() or os.environ.get("WECHAT_MP_APPID") or "").strip()
    secret = (_req_secret.get() or os.environ.get("WECHAT_MP_APPSECRET") or "").strip()
    if not appid or not secret:
        raise NeedAuthError(
            "尚未授权：请先在连接器里点「连接」，填写公众号 AppID 和 AppSecret；"
            "并确认本服务的固定出口 IP 已加入公众号接口 IP 白名单（否则微信会返回 40164）。"
        )
    return appid, secret


_TOKEN_CACHE = {}
_TOKEN_LOCK = threading.Lock()


def cred_key(appid, secret):
    return hashlib.sha256((appid + "\x00" + secret).encode("utf-8")).hexdigest()


def read_token_cache(appid, secret):
    with _TOKEN_LOCK:
        entry = _TOKEN_CACHE.get(cred_key(appid, secret))
    if entry and entry["expires_at"] > time.time() + 60:
        return entry["access_token"]
    return None


def write_token_cache(appid, secret, token, expires_in):
    with _TOKEN_LOCK:
        _TOKEN_CACHE[cred_key(appid, secret)] = {
            "access_token": token,
            "expires_at": time.time() + max(60, int(expires_in) - 300),
        }


def get_access_token(force_refresh=False):
    appid, secret = credentials()
    if not force_refresh:
        cached = read_token_cache(appid, secret)
        if cached:
            return cached
    body = {"grant_type": "client_credential", "appid": appid, "secret": secret}
    if force_refresh:
        body["force_refresh"] = True
    response = http_request("POST", API_BASE + "/cgi-bin/stable_token", body=body)
    if "errcode" in response and response["errcode"] not in (0,):
        raise WechatError(response["errcode"], response.get("errmsg", ""), "/cgi-bin/stable_token")
    token = response.get("access_token")
    if not token:
        raise ToolError("获取 access_token 失败：响应中缺少 access_token 字段。")
    write_token_cache(appid, secret, token, response.get("expires_in", 7200))
    return token


def call_api(path, payload=None, method="POST", params=None, retry_auth=True):
    token = get_access_token()
    query = {"access_token": token}
    if params:
        query.update(params)
    url = API_BASE + path + "?" + urllib.parse.urlencode(query)
    response = http_request(method, url, body=payload)
    code = response.get("errcode") if isinstance(response, dict) else None
    if code in TOKEN_ERROR_CODES and retry_auth:
        get_access_token(force_refresh=True)
        return call_api(path, payload=payload, method=method, params=params, retry_auth=False)
    if code == 43002 and method == "GET" and retry_auth:
        return call_api(path, payload=payload, method="POST", params=params, retry_auth=False)
    if code and code != 0 and isinstance(response, dict):
        raise WechatError(code, response.get("errmsg", ""), path)
    return response


def _decode_image_base64(value):
    if not isinstance(value, str) or not value.strip():
        raise ToolError("请提供 image_base64（可带 data:image/png;base64, 前缀）或 image_url。")
    raw = value.strip()
    if "," in raw and raw.lstrip().lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=False)
    except Exception:
        raise ToolError("image_base64 不是合法的 base64 字符串。")


def _download_image(url):
    if not isinstance(url, str) or not url.lower().startswith(("http://", "https://")):
        raise ToolError("image_url 必须是 http(s) 开头的公网图片地址。")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "xiami-ma-wechat-mp/1.1"})
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    except Exception as exc:
        raise ToolError("下载 image_url 失败：%s" % exc)


def upload_media_bytes(path, file_bytes, filename, extra_params=None):
    boundary = "----XiamiMaWu" + uuid.uuid4().hex
    body = bytearray()
    body.extend(("--%s\r\n" % boundary).encode("utf-8"))
    body.extend(('Content-Disposition: form-data; name="media"; filename="%s"\r\n' % filename).encode("utf-8"))
    body.extend(b"Content-Type: application/octet-stream\r\n\r\n")
    body.extend(file_bytes)
    body.extend(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    token = get_access_token()
    query = {"access_token": token}
    if extra_params:
        query.update(extra_params)
    url = API_BASE + path + "?" + urllib.parse.urlencode(query)
    response = http_request(
        "POST", url, body=bytes(body),
        headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
    )
    code = response.get("errcode") if isinstance(response, dict) else None
    if code in TOKEN_ERROR_CODES:
        get_access_token(force_refresh=True)
        return upload_media_bytes(path, file_bytes, filename, extra_params=extra_params)
    if code and code != 0:
        raise WechatError(code, response.get("errmsg", ""), path)
    return response


def resolve_image_bytes(args):
    if args.get("image_base64"):
        data = _decode_image_base64(args["image_base64"])
        return data, args.get("image_filename") or "image.png"
    if args.get("image_url"):
        data = _download_image(args["image_url"])
        parsed = urllib.parse.urlparse(args["image_url"])
        name = os.path.basename(parsed.path) or "image.png"
        return data, name
    raise ToolError("云端服务无法读取本机路径，请改用 image_base64 或 image_url 传图。")


def parse_date(value, label):
    if not isinstance(value, str):
        raise ToolError("%s 必须是 YYYY-MM-DD 格式的字符串。" % label)
    try:
        return datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ToolError("%s 格式错误，应为 YYYY-MM-DD，实际收到：%s" % (label, value))


DATACUBE_ENDPOINTS = {
    "user_summary": ("/datacube/getusersummary", 7, "用户增减数据（按渠道）"),
    "user_cumulate": ("/datacube/getusercumulate", 7, "累计用户数据"),
    "article_summary": ("/datacube/getarticlesummary", 7, "图文群发每日数据"),
    "article_total": ("/datacube/getarticletotal", 7, "图文群发总数据"),
    "user_read": ("/datacube/getuserread", 7, "图文阅读概况数据"),
    "user_share": ("/datacube/getusershare", 7, "图文转发概况数据"),
    "user_read_hour": ("/datacube/getuserreadhour", 1, "图文阅读分时数据"),
    "user_share_hour": ("/datacube/getusersharehour", 1, "图文转发分时数据"),
    "article_read": ("/datacube/getarticleread", 1, "发表内容每日阅读数据（2025-11-01 起）"),
    "article_share": ("/datacube/getarticleshare", 1, "发表内容每日分享数据"),
    "biz_summary": ("/datacube/getbizsummary", 7, "发表内容概况总数据"),
    "article_total_detail": ("/datacube/getarticletotaldetail", 7, "发表内容详细数据"),
    "message_upstream": ("/datacube/getupstreammsg", 7, "消息发送概况数据"),
    "message_upstream_hour": ("/datacube/getupstreammsghour", 1, "消息分时数据"),
    "message_upstream_week": ("/datacube/getupstreammsgweek", 30, "消息周数据"),
    "message_upstream_month": ("/datacube/getupstreammsgmonth", 30, "消息月数据"),
    "message_dist": ("/datacube/getupstreammsgdist", 7, "消息用户分布数据"),
    "message_dist_week": ("/datacube/getupstreammsgdistweek", 30, "消息用户分布周数据"),
    "message_dist_month": ("/datacube/getupstreammsgdistmonth", 30, "消息用户分布月数据"),
}


def split_ranges(begin, end, max_days):
    chunks = []
    cursor = begin
    while cursor <= end:
        chunk_end = min(cursor + datetime.timedelta(days=max_days - 1), end)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + datetime.timedelta(days=1)
    return chunks


def tool_check_connection(args):
    appid, _ = credentials()
    token = get_access_token(force_refresh=False)
    masked = appid[:6] + "****" + appid[-4:] if len(appid) > 10 else "****"
    return {
        "connected": True, "appid": masked,
        "token_status": "有效（access_token 已获取并缓存在服务端内存，未明文返回）",
        "api_base": API_BASE,
        "hint": "如调用业务接口报 40164，请把本服务的固定出口 IP 加入公众号接口 IP 白名单。",
    }


def tool_upload_content_image(args):
    data, name = resolve_image_bytes(args)
    response = upload_media_bytes("/cgi-bin/media/uploadimg", data, name)
    return {"url": response.get("url"), "note": "可将该 URL 直接写入草稿文章的 content HTML 中。"}


def tool_add_material(args):
    data, name = resolve_image_bytes(args)
    response = upload_media_bytes("/cgi-bin/material/add_material", data, name, extra_params={"type": "image"})
    return {"media_id": response.get("media_id"), "url": response.get("url"),
            "note": "media_id 可用作图文草稿的 thumb_media_id，或图片消息的 image_media_id。"}


def build_article_from_args(args):
    article_type = args.get("article_type") or "news"
    article = {"article_type": article_type, "title": args.get("title"), "content": args.get("content")}
    for key in ("author", "digest", "content_source_url", "thumb_media_id"):
        if args.get(key) is not None:
            article[key] = args[key]
    for key in ("need_open_comment", "only_fans_can_comment"):
        if args.get(key) is not None:
            article[key] = int(args[key])
    image_ids = args.get("image_media_ids")
    if article_type == "newspic":
        if not isinstance(image_ids, list) or not image_ids:
            raise ToolError("图片消息（newspic）必须提供 image_media_ids（至少 1 个永久图片素材 media_id，最多 20 个）。")
        article["image_info"] = {"image_list": [{"image_media_id": str(item)} for item in image_ids]}
    elif image_ids:
        raise ToolError("image_media_ids 仅适用于 article_type=newspic；图文消息请使用 thumb_media_id 作为封面。")
    if args.get("cover_crop_percent_list"):
        article["cover_info"] = {"crop_percent_list": args["cover_crop_percent_list"]}
    if not article.get("title") or not article.get("content"):
        raise ToolError("新增草稿必须提供 title 和 content。")
    if article_type == "news" and not article.get("thumb_media_id"):
        raise ToolError("图文消息草稿必须提供 thumb_media_id（永久图片素材 media_id，可先用 wmp_add_material 上传封面）。")
    return article


def tool_draft_add(args):
    articles = args.get("articles")
    if articles is not None:
        if not isinstance(articles, list) or not articles:
            raise ToolError("articles 必须是非空数组。")
    else:
        articles = [build_article_from_args(args)]
    for article in articles:
        if not isinstance(article, dict):
            raise ToolError("articles 中的每一项必须是对象。")
        if not article.get("title") or not article.get("content"):
            raise ToolError("每篇文章都必须包含 title 和 content。")
    response = call_api("/cgi-bin/draft/add", payload={"articles": articles})
    return {"media_id": response.get("media_id"), "created": True, "article_count": len(articles),
            "hint": "草稿已存入公众号草稿箱，可在公众平台官网查看；发布前请在预览中确认排版。"}


def tool_draft_list(args):
    offset = int(args.get("offset", 0))
    count = int(args.get("count", 10))
    if count < 1 or count > 20:
        raise ToolError("count 必须在 1 到 20 之间。")
    no_content = int(args.get("no_content", 1))
    return call_api("/cgi-bin/draft/batchget", payload={"offset": offset, "count": count, "no_content": no_content})


def tool_draft_get(args):
    media_id = args.get("media_id")
    if not media_id:
        raise ToolError("请提供草稿的 media_id。可先用 wmp_draft_list 获取列表。")
    return call_api("/cgi-bin/draft/get", payload={"media_id": media_id})


def tool_draft_update(args):
    media_id, index = args.get("media_id"), args.get("index")
    article = args.get("article")
    if not media_id or index is None:
        raise ToolError("请提供 media_id 和 index（要更新的文章序号，第一篇为 0）。")
    if not isinstance(article, dict):
        raise ToolError("请提供 article 对象，字段与新增草稿的单篇文章相同。")
    if not article.get("title") or not article.get("content"):
        raise ToolError("article 必须包含 title 和 content。")
    response = call_api("/cgi-bin/draft/update", payload={"media_id": media_id, "index": int(index), "articles": article})
    return {"updated": True, "media_id": media_id, "index": int(index), "response": response}


def tool_draft_delete(args):
    media_id = args.get("media_id")
    if not media_id:
        raise ToolError("请提供要删除的草稿 media_id。")
    response = call_api("/cgi-bin/draft/delete", payload={"media_id": media_id})
    return {"deleted": True, "media_id": media_id, "response": response, "hint": "该操作不可撤销。"}


def tool_draft_count(args):
    response = call_api("/cgi-bin/draft/count", method="GET")
    return {"total_count": response.get("total_count", 0)}


def tool_datacube_query(args):
    endpoint = args.get("endpoint")
    if endpoint not in DATACUBE_ENDPOINTS:
        raise ToolError("未知的 endpoint：%s。可选值：%s" % (endpoint, ", ".join(sorted(DATACUBE_ENDPOINTS))))
    path, max_days, label = DATACUBE_ENDPOINTS[endpoint]
    begin = parse_date(args.get("begin_date"), "begin_date")
    end = parse_date(args.get("end_date"), "end_date")
    if begin > end:
        raise ToolError("begin_date 不能晚于 end_date。")
    today = datetime.date.today()
    if end >= today:
        end = today - datetime.timedelta(days=1)
    if begin > end:
        raise ToolError("begin_date 不能是今天或未来日期，微信数据最早只到前一日。")
    auto_split = args.get("auto_split", True)
    chunks = split_ranges(begin, end, max_days)
    if len(chunks) > 1 and not auto_split:
        raise ToolError("%s 单次最多查询 %s 天，但请求跨度为 %s 天。请缩小日期范围，或设置 auto_split=true 自动分段查询。"
                        % (label, max_days, (end - begin).days + 1))
    merged, chunk_info, other_fields = [], [], {}
    for chunk_begin, chunk_end in chunks:
        response = call_api(path, payload={"begin_date": chunk_begin.isoformat(), "end_date": chunk_end.isoformat()})
        if isinstance(response, dict) and "list" in response:
            merged.extend(response.get("list") or [])
            for key, value in response.items():
                if key != "list":
                    other_fields[key] = value
        chunk_info.append({"begin_date": chunk_begin.isoformat(), "end_date": chunk_end.isoformat(),
                           "records": len(response.get("list", [])) if isinstance(response, dict) else 0})
    result = {"endpoint": endpoint, "description": label, "begin_date": begin.isoformat(),
              "end_date": end.isoformat(), "chunks": chunk_info, "list": merged, "total_records": len(merged)}
    result.update(other_fields)
    if len(chunks) > 1:
        result["note"] = "原查询跨度超过接口单次限制，已自动分段查询并合并 list；不同端点的 list 字段结构可能不同。"
    return result


TOOLS = [
    {"name": "wmp_check_connection",
     "description": "检查公众号连接器是否已成功授权、access_token 是否可用。不返回 token 明文。用户问「公众号连上了吗」「授权是否生效」时使用。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "wmp_upload_content_image",
     "description": "上传图片作为文章正文图片，返回微信图片 URL（必须把该 URL 写进草稿 content 的 HTML，外部图片链接会被微信过滤）。云端无法读取本机路径，请用 image_base64（可带 data: 前缀）或 image_url 公网地址传图。",
     "inputSchema": {"type": "object", "properties": {
         "image_base64": {"type": "string", "description": "图片 base64 字符串，可带 data:image/png;base64, 前缀"},
         "image_url": {"type": "string", "description": "公网 https 图片地址，服务端自行下载"},
         "image_filename": {"type": "string", "description": "可选，图片文件名"}}}},
    {"name": "wmp_add_material",
     "description": "上传图片为公众号永久素材，返回 media_id，用作图文草稿封面 thumb_media_id 或图片消息素材 image_media_id。用 image_base64 或 image_url 传图。",
     "inputSchema": {"type": "object", "properties": {
         "image_base64": {"type": "string", "description": "图片 base64 字符串，可带 data: 前缀"},
         "image_url": {"type": "string", "description": "公网 https 图片地址"},
         "image_filename": {"type": "string", "description": "可选，图片文件名"}}}},
    {"name": "wmp_draft_add",
     "description": "把文章存入公众号草稿箱（不直接群发）。两种用法：1) 传 articles 数组完整透传微信字段；2) 传单篇字段 title/content，图文消息另需 thumb_media_id，图片消息（newspic）另需 image_media_ids。可传 need_open_comment / only_fans_can_comment / author / digest / content_source_url。用户说「存草稿」「加到草稿箱」时使用。",
     "inputSchema": {"type": "object", "properties": {
         "articles": {"type": "array", "items": {"type": "object"}, "description": "完整透传给 /cgi-bin/draft/add 的 articles 数组"},
         "title": {"type": "string", "description": "标题，不超过 32 字"},
         "content": {"type": "string", "description": "正文 HTML，正文图片 URL 必须来自 wmp_upload_content_image"},
         "article_type": {"type": "string", "enum": ["news", "newspic"], "description": "图文消息 news（默认）或图片消息 newspic"},
         "author": {"type": "string"}, "digest": {"type": "string"}, "content_source_url": {"type": "string"},
         "thumb_media_id": {"type": "string", "description": "图文消息封面永久素材 media_id"},
         "image_media_ids": {"type": "array", "items": {"type": "string"}, "description": "图片消息的图片素材 media_id 列表，最多 20 张"},
         "need_open_comment": {"type": "integer", "enum": [0, 1]},
         "only_fans_can_comment": {"type": "integer", "enum": [0, 1]},
         "cover_crop_percent_list": {"type": "array", "items": {"type": "object"}}}}},
    {"name": "wmp_draft_list",
     "description": "获取公众号草稿箱列表，支持分页。返回 total_count / item_count / item，每项含 media_id、标题、文章类型、更新时间。",
     "inputSchema": {"type": "object", "properties": {
         "offset": {"type": "integer", "default": 0}, "count": {"type": "integer", "default": 10},
         "no_content": {"type": "integer", "enum": [0, 1], "default": 1}}}},
    {"name": "wmp_draft_get",
     "description": "按 media_id 获取某篇草稿的完整内容（含正文 HTML）。",
     "inputSchema": {"type": "object", "properties": {"media_id": {"type": "string"}}, "required": ["media_id"]}},
    {"name": "wmp_draft_update",
     "description": "修改草稿箱里某篇草稿中的一篇文章（media_id + index + article）。会覆盖原内容，修改前建议先 wmp_draft_get 确认。属于写操作，执行前请向用户确认。",
     "inputSchema": {"type": "object", "properties": {
         "media_id": {"type": "string"}, "index": {"type": "integer"}, "article": {"type": "object"}},
         "required": ["media_id", "index", "article"]}},
    {"name": "wmp_draft_delete",
     "description": "删除草稿箱中的指定草稿，不可撤销。执行前必须先向用户确认。",
     "inputSchema": {"type": "object", "properties": {"media_id": {"type": "string"}}, "required": ["media_id"]}},
    {"name": "wmp_draft_count",
     "description": "获取草稿箱中草稿的总数，不返回内容。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "wmp_datacube_query",
     "description": "查询公众号后台数据统计（datacube）：粉丝增减/累计、图文阅读转发、发表内容阅读分享、消息概况与用户分布等。endpoint 必填，取值 user_summary / user_cumulate / article_summary / article_total / user_read / user_share / user_read_hour / user_share_hour / article_read / article_share / biz_summary / article_total_detail / message_upstream / message_upstream_hour / message_upstream_week / message_upstream_month / message_dist / message_dist_week / message_dist_month。传 begin_date 和 end_date（YYYY-MM-DD），跨度超限默认自动分段合并。数据一般每日 8 点后更新，最新可查到前一日。",
     "inputSchema": {"type": "object", "properties": {
         "endpoint": {"type": "string"}, "begin_date": {"type": "string"},
         "end_date": {"type": "string"}, "auto_split": {"type": "boolean", "default": True}},
         "required": ["endpoint", "begin_date", "end_date"]}},
]

TOOL_HANDLERS = {
    "wmp_check_connection": tool_check_connection,
    "wmp_upload_content_image": tool_upload_content_image,
    "wmp_add_material": tool_add_material,
    "wmp_draft_add": tool_draft_add,
    "wmp_draft_list": tool_draft_list,
    "wmp_draft_get": tool_draft_get,
    "wmp_draft_update": tool_draft_update,
    "wmp_draft_delete": tool_draft_delete,
    "wmp_draft_count": tool_draft_count,
    "wmp_datacube_query": tool_datacube_query,
}


def handle_request(request):
    """返回 JSON-RPC 响应 dict；对通知（无 id）返回 None。"""
    request_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}

    if request_id is None:
        return None  # notifications/initialized 等无需回复

    if method == "initialize":
        client_version = params.get("protocolVersion") or "2025-06-18"
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "protocolVersion": client_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32602, "message": "未知工具：%s" % name}}
        try:
            data = handler(arguments)
            return {"jsonrpc": "2.0", "id": request_id, "result": text_result(data)}
        except ToolError as exc:
            return {"jsonrpc": "2.0", "id": request_id,
                    "result": text_result("错误：" + str(exc), is_error=True)}
        except Exception as exc:
            log("工具 %s 异常：%s" % (name, exc))
            return {"jsonrpc": "2.0", "id": request_id,
                    "result": text_result("工具执行异常：%s" % exc, is_error=True)}
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": -32601, "message": "不支持的方法：%s" % method}}


class MCPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[http] " + (fmt % args) + "\n")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")

    def _send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self._cors()
        self.end_headers()

    def do_GET(self):
        # 健康检查
        if self.path.split("?")[0] in ("/", "/health", "/mcp"):
            self._send_json(200, {"status": "ok", "server": SERVER_NAME,
                                  "version": SERVER_VERSION, "transport": "streamable-http"})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length else b""
        try:
            request = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"jsonrpc": "2.0", "id": None,
                                  "error": {"code": -32700, "message": "invalid JSON"}})
            return

        appid = self.headers.get("X-WeChat-AppId") or self.headers.get("X-WeChat-AppID") or os.environ.get("WECHAT_MP_APPID") or ""
        secret = self.headers.get("X-WeChat-AppSecret") or self.headers.get("X-WeChat-AppSECRET") or os.environ.get("WECHAT_MP_APPSECRET") or ""

        def process_one(msg):
            t1 = _req_appid.set(appid.strip())
            t2 = _req_secret.set(secret.strip())
            try:
                return handle_request(msg)
            finally:
                _req_appid.reset(t1)
                _req_secret.reset(t2)

        if isinstance(request, list):
            responses = [r for r in (process_one(m) for m in request) if r is not None]
            if not responses:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self._cors()
                self.end_headers()
            else:
                self._send_json(200, responses)
            return

        if not isinstance(request, dict):
            self._send_json(400, {"jsonrpc": "2.0", "id": None,
                                  "error": {"code": -32600, "message": "invalid request"}})
            return

        response = process_one(request)
        if response is None:
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self._cors()
            self.end_headers()
        else:
            self._send_json(200, response)


def run_stdio():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict) or "id" not in request:
            continue
        try:
            response = handle_request(request)
        except Exception as exc:
            response = {"jsonrpc": "2.0", "id": request.get("id"),
                        "error": {"code": -32603, "message": "内部错误：%s" % exc}}
        if response is not None:
            send_jsonrpc(response)


def main():
    port = os.environ.get("PORT")
    if port:
        port = int(port)
        host = os.environ.get("HOST", "0.0.0.0")
        server = ThreadingHTTPServer((host, port), MCPHandler)
        log("streamable-http 服务已启动，监听 %s:%d" % (host, port))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    else:
        run_stdio()


if __name__ == "__main__":
    main()
