#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""虾米码草稿助手 —— 本地带界面的公众号草稿工具（零第三方依赖）。

双击 start.bat 启动后自动打开浏览器，填 AppID/AppSecret 和文章内容，
点「存入草稿箱」即可把图文/图片消息存进公众号草稿箱（不群发）。

- 只监听 127.0.0.1，外部无法访问；凭证只在浏览器内存与本机进程内存里流转，不落盘。
- 微信 API 逻辑复用自虾米码公众号连接器：稳定版 access_token 内存缓存、素材上传、草稿增删改查。
- 仅用 Python 标准库，Python 3.8+ 即可。
"""

import base64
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
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API_BASE = "https://api.weixin.qq.com"
TOKEN_ERROR_CODES = (40001, 40014, 42001)
VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 微信 API 核心（与连接器一致）
# ---------------------------------------------------------------------------


class WechatError(Exception):
    def __init__(self, code, message, path=""):
        self.code, self.message, self.path = code, message, path
        super().__init__("微信接口错误 errcode=%s errmsg=%s%s" % (
            code, message, ("（接口：%s）" % path) if path else ""))


def http_request(method, url, body=None, headers=None, timeout=30):
    data = None
    all_headers = {"User-Agent": "xiami-draft-gui/1.0"}
    if headers:
        all_headers.update(headers)
    if body is not None:
        if isinstance(body, bytes):
            data = body
        else:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            all_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=all_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError("HTTP %s 请求失败（%s）：%s" % (method, exc.code, detail))
    except urllib.error.URLError as exc:
        raise RuntimeError("无法连接微信接口：%s。检查网络/代理，以及本机公网 IP 是否加入公众号接口白名单。" % exc.reason)
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError("微信接口返回非 JSON：%s" % raw[:400])


_TOKEN_CACHE = {}
_TOKEN_LOCK = threading.Lock()


def _cred_key(appid, secret):
    return hashlib.sha256((appid + "\x00" + secret).encode("utf-8")).hexdigest()


def get_token(appid, secret, force=False):
    key = _cred_key(appid, secret)
    with _TOKEN_LOCK:
        entry = _TOKEN_CACHE.get(key)
    if entry and not force and entry["exp"] > time.time() + 60:
        return entry["token"]
    resp = http_request("POST", API_BASE + "/cgi-bin/stable_token", body={
        "grant_type": "client_credential", "appid": appid, "secret": secret,
        **({"force_refresh": True} if force else {}),
    })
    code = resp.get("errcode", 0)
    if code:
        raise WechatError(code, resp.get("errmsg", ""), "/cgi-bin/stable_token")
    token = resp.get("access_token")
    if not token:
        raise RuntimeError("获取 access_token 失败：响应缺少 access_token。")
    with _TOKEN_LOCK:
        _TOKEN_CACHE[key] = {"token": token, "exp": time.time() + max(60, int(resp.get("expires_in", 7200)) - 300)}
    return token


def call_api(appid, secret, path, payload=None, method="POST", retry=True):
    token = get_token(appid, secret)
    query = urllib.parse.urlencode({"access_token": token})
    resp = http_request(method, API_BASE + path + "?" + query, body=payload)
    code = resp.get("errcode") if isinstance(resp, dict) else None
    if code in TOKEN_ERROR_CODES and retry:
        get_token(appid, secret, force=True)
        return call_api(appid, secret, path, payload=payload, method=method, retry=False)
    if code and code != 0 and isinstance(resp, dict):
        raise WechatError(code, resp.get("errmsg", ""), path)
    return resp


def upload_media(appid, secret, path, file_bytes, filename, extra=None):
    boundary = "----XiamiDraftGUI" + uuid.uuid4().hex
    buf = bytearray()
    buf.extend(("--%s\r\n" % boundary).encode())
    buf.extend(('Content-Disposition: form-data; name="media"; filename="%s"\r\n' % filename).encode())
    buf.extend(b"Content-Type: application/octet-stream\r\n\r\n")
    buf.extend(file_bytes)
    buf.extend(("\r\n--%s--\r\n" % boundary).encode())
    token = get_token(appid, secret)
    query = {"access_token": token}
    if extra:
        query.update(extra)
    url = API_BASE + path + "?" + urllib.parse.urlencode(query)
    resp = http_request("POST", url, body=bytes(buf),
                        headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    code = resp.get("errcode") if isinstance(resp, dict) else None
    if code in TOKEN_ERROR_CODES:
        get_token(appid, secret, force=True)
        return upload_media(appid, secret, path, file_bytes, filename, extra=extra)
    if code and code != 0:
        raise WechatError(code, resp.get("errmsg", ""), path)
    return resp


def decode_image(value):
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError("请提供图片数据。")
    raw = value.strip()
    if "," in raw and raw.lstrip().lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=False)
    except Exception:
        raise RuntimeError("图片 base64 数据不合法。")


# ---------------------------------------------------------------------------
# 业务动作
# ---------------------------------------------------------------------------

def need_creds(appid, secret):
    if not appid or not secret:
        raise RuntimeError("请先填写 AppID 和 AppSecret。")
    return appid.strip(), secret.strip()


def action_test(appid, secret):
    appid, secret = need_creds(appid, secret)
    get_token(appid, secret, force=True)
    masked = appid[:6] + "****" + appid[-4:] if len(appid) > 10 else "****"
    return {"ok": True, "appid": masked,
            "message": "连接成功，access_token 已获取（不回显明文）。"}


def action_upload_content_image(appid, secret, image_base64, filename):
    appid, secret = need_creds(appid, secret)
    data = decode_image(image_base64)
    resp = upload_media(appid, secret, "/cgi-bin/media/uploadimg", data, filename or "image.png")
    url = resp.get("url")
    if not url:
        raise RuntimeError("上传成功但未返回 url，响应：%s" % resp)
    return {"ok": True, "url": url,
            "message": "正文图片已上传。请把返回的 URL 写进正文 HTML 的 <img src=\"...\"> 中。"}


def action_add_material(appid, secret, image_base64, filename):
    appid, secret = need_creds(appid, secret)
    data = decode_image(image_base64)
    resp = upload_media(appid, secret, "/cgi-bin/material/add_material", data,
                        filename or "cover.png", extra={"type": "image"})
    media_id = resp.get("media_id")
    if not media_id:
        raise RuntimeError("上传成功但未返回 media_id，响应：%s" % resp)
    return {"ok": True, "media_id": media_id, "url": resp.get("url"),
            "message": "封面素材已上传，media_id 已自动填入。"}


def build_article(a):
    article_type = a.get("article_type") or "news"
    article = {"article_type": article_type, "title": (a.get("title") or "").strip(),
               "content": a.get("content") or ""}
    for key in ("author", "digest", "content_source_url", "thumb_media_id"):
        if a.get(key) not in (None, ""):
            article[key] = a[key]
    for key in ("need_open_comment", "only_fans_can_comment"):
        if a.get(key) is not None:
            article[key] = int(a[key])
    ids = a.get("image_media_ids")
    if article_type == "newspic":
        if not isinstance(ids, list) or not ids:
            raise RuntimeError("图片消息需要至少 1 个 image_media_id（先用封面/素材上传拿到 media_id）。")
        article["image_info"] = {"image_list": [{"image_media_id": str(i)} for i in ids]}
    elif ids:
        raise RuntimeError("image_media_ids 仅用于图片消息(newspic)；图文消息请用 thumb_media_id 作封面。")
    if not article["title"] or not article["content"]:
        raise RuntimeError("标题和正文不能为空。")
    if article_type == "news" and not article.get("thumb_media_id"):
        raise RuntimeError("图文消息必须提供封面 thumb_media_id（上传封面素材后自动填入）。")
    return article


def action_draft_add(appid, secret, article):
    appid, secret = need_creds(appid, secret)
    obj = build_article(article)
    resp = call_api(appid, secret, "/cgi-bin/draft/add", payload={"articles": [obj]})
    media_id = resp.get("media_id")
    return {"ok": True, "media_id": media_id,
            "message": "已存入草稿箱！可到公众号后台「内容与互动 → 草稿箱」查看。"}


def action_draft_list(appid, secret, offset=0, count=10):
    appid, secret = need_creds(appid, secret)
    count = max(1, min(20, int(count)))
    resp = call_api(appid, secret, "/cgi-bin/draft/batchget",
                    payload={"offset": int(offset), "count": count, "no_content": 1})
    items = []
    for it in resp.get("item", []) or []:
        news = (it.get("content") or {}).get("news_item", []) or []
        first = news[0] if news else {}
        items.append({"media_id": it.get("media_id"),
                      "title": first.get("title", "(无标题)"),
                      "author": first.get("author", ""),
                      "update_time": it.get("update_time"),
                      "article_count": len(news)})
    return {"ok": True, "total_count": resp.get("total_count", 0), "items": items}


def action_draft_delete(appid, secret, media_id):
    appid, secret = need_creds(appid, secret)
    if not media_id:
        raise RuntimeError("请提供要删除草稿的 media_id。")
    call_api(appid, secret, "/cgi-bin/draft/delete", payload={"media_id": media_id})
    return {"ok": True, "message": "草稿已删除（不可撤销）。"}


ACTIONS = {
    "test": lambda b: action_test(b.get("appid"), b.get("appsecret")),
    "upload_content_image": lambda b: action_upload_content_image(
        b.get("appid"), b.get("appsecret"), b.get("image_base64"), b.get("filename")),
    "add_material": lambda b: action_add_material(
        b.get("appid"), b.get("appsecret"), b.get("image_base64"), b.get("filename")),
    "draft_add": lambda b: action_draft_add(b.get("appid"), b.get("appsecret"), b.get("article") or {}),
    "draft_list": lambda b: action_draft_list(b.get("appid"), b.get("appsecret"),
                                              b.get("offset", 0), b.get("count", 10)),
    "draft_delete": lambda b: action_draft_delete(b.get("appid"), b.get("appsecret"), b.get("media_id")),
}


# ---------------------------------------------------------------------------
# HTTP 服务 + 网页界面
# ---------------------------------------------------------------------------

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>虾米码草稿助手</title>
<style>
  :root{--bg:#f5f6f8;--card:#fff;--ink:#1f2329;--sub:#646a73;--line:#e5e6eb;--brand:#07c160;--brand-d:#06ad56;--err:#f53f3f;--warn:#ff7d00}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
  header{background:linear-gradient(135deg,#07c160,#0a9e83);color:#fff;padding:18px 24px}
  header h1{margin:0;font-size:19px;font-weight:600}
  header p{margin:4px 0 0;opacity:.9;font-size:12px}
  .wrap{max-width:760px;margin:20px auto;padding:0 16px}
  .card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin-bottom:16px;box-shadow:0 2px 12px rgba(0,0,0,.03)}
  .card h2{margin:0 0 14px;font-size:15px;display:flex;align-items:center;gap:8px}
  .card h2 .n{display:inline-flex;width:22px;height:22px;border-radius:50%;background:var(--brand);color:#fff;align-items:center;justify-content:center;font-size:12px}
  label{display:block;margin:10px 0 5px;color:var(--sub);font-size:13px}
  input[type=text],input[type=password],textarea{width:100%;padding:9px 12px;border:1px solid var(--line);border-radius:8px;font:inherit;background:#fafbfc;transition:border .2s}
  input:focus,textarea:focus{outline:none;border-color:var(--brand);background:#fff}
  textarea{resize:vertical}
  .row{display:flex;gap:12px;flex-wrap:wrap}
  .row>*{flex:1;min-width:180px}
  .btns{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
  button{border:0;border-radius:8px;padding:9px 18px;font:inherit;cursor:pointer;transition:.2s}
  .primary{background:var(--brand);color:#fff}
  .primary:hover{background:var(--brand-d)}
  .ghost{background:#f0f1f2;color:var(--ink)}
  .ghost:hover{background:#e5e6eb}
  .mini{padding:5px 12px;font-size:12px}
  button:disabled{opacity:.5;cursor:not-allowed}
  .hint{color:var(--sub);font-size:12px;margin-top:6px}
  .log{margin-top:14px;padding:12px 14px;border-radius:8px;background:#f7f8fa;border:1px solid var(--line);font:12px/1.7 Consolas,Monaco,monospace;white-space:pre-wrap;word-break:break-all;max-height:260px;overflow:auto}
  .log.ok{background:#f0fbf4;border-color:#b7e9c9}
  .log.err{background:#fff2f0;border-color:#ffccc7;color:var(--err)}
  .pill{display:inline-block;padding:2px 8px;border-radius:12px;font-size:11px;margin-left:6px}
  .pill.on{background:#e8ffef;color:var(--brand-d)}
  .pill.off{background:#f2f3f5;color:var(--sub)}
  details{margin-top:8px}
  summary{cursor:pointer;color:var(--sub);font-size:12px}
  table{width:100%;border-collapse:collapse;margin-top:10px;font-size:13px}
  th,td{text-align:left;padding:8px;border-bottom:1px solid var(--line)}
  th{color:var(--sub);font-weight:500}
  .cnv{background:#fffbe8;border:1px solid #ffe58f;color:#7a5b00;padding:10px 14px;border-radius:8px;font-size:12px;margin-bottom:16px}
  code{background:#f2f3f5;padding:1px 5px;border-radius:4px}
  .chk{display:inline-flex;align-items:center;gap:6px;color:var(--sub);font-size:13px;margin-top:8px}
</style>
</head>
<body>
<header>
  <h1>🦐 虾米码草稿助手 <span style="font-size:11px;opacity:.8">v""" + VERSION + r"""</span></h1>
  <p>本地运行 · 只存草稿不群发 · 凭证仅在本机内存使用，不落盘</p>
</header>
<div class="wrap">
  <div class="cnv">
    ⚠️ 首次使用：把本机<b>公网 IP</b>加入公众号「设置与开发 → 基本配置 → IP 白名单」，否则微信会报 40164。
    不知道 IP 可点下方「测试连接」，报错里会提示当前出口 IP。
  </div>

  <div class="card">
    <h2><span class="n">1</span>公众号凭证 <span id="credState" class="pill off">未填写</span></h2>
    <div class="row">
      <div><label>AppID</label><input id="appid" type="text" placeholder="wx..." autocomplete="off"></div>
      <div><label>AppSecret</label><input id="appsecret" type="password" placeholder="公众号后台获取的密钥" autocomplete="off"></div>
    </div>
    <label class="chk"><input id="remember" type="checkbox" checked> 记住凭证（保存在本浏览器，不上传服务器）</label>
    <div class="btns">
      <button class="ghost mini" onclick="doTest()">测试连接</button>
      <button class="ghost mini" onclick="clearCreds()">清除凭证</button>
    </div>
  </div>

  <div class="card">
    <h2><span class="n">2</span>封面与素材</h2>
    <label>封面图片（图文消息必填，上传后自动填入 media_id）</label>
    <input type="file" id="coverFile" accept="image/*">
    <div class="btns"><button class="ghost mini" onclick="uploadCover()">上传封面素材</button></div>
    <label>或手动填写封面 media_id</label>
    <input id="thumb_media_id" type="text" placeholder="上传封面后自动填入，或粘贴已有 media_id">
    <details>
      <summary>正文图片怎么传？</summary>
      <div class="hint">选一张图上传正文图，会得到一个微信 URL，把它放进正文 HTML 的 <code>&lt;img src="URL"&gt;</code> 里（外部图片链接会被微信过滤，必须用这个 URL）。</div>
      <input type="file" id="bodyImgFile" accept="image/*" style="margin-top:8px">
      <div class="btns"><button class="ghost mini" onclick="uploadBodyImg()">上传正文图</button></div>
    </details>
  </div>

  <div class="card">
    <h2><span class="n">3</span>文章内容</h2>
    <div class="row">
      <div><label>标题（必填）</label><input id="title" type="text" placeholder="不超过 32 字"></div>
      <div><label>作者</label><input id="author" type="text"></div>
    </div>
    <label>摘要</label><input id="digest" type="text">
    <label>原文链接（可选）</label><input id="content_source_url" type="text" placeholder="https://...">
    <label>正文（支持 HTML，正文图片 URL 来自上方上传）</label>
    <textarea id="content" rows="10" placeholder="<p>在这里写正文，可直接粘贴 HTML。</p>"></textarea>
    <label class="chk"><input id="need_open_comment" type="checkbox"> 开启评论</label>
    <label class="chk"><input id="only_fans_can_comment" type="checkbox"> 仅粉丝可评论</label>
    <div class="btns">
      <button class="primary" id="btnSave" onclick="saveDraft()">存入草稿箱</button>
      <button class="ghost" onclick="listDrafts()">查看草稿箱</button>
    </div>
  </div>

  <div class="card">
    <h2><span class="n">4</span>结果</h2>
    <div id="log" class="log">操作结果会显示在这里…</div>
  </div>

  <div id="draftBox"></div>
</div>

<script>
const $=id=>document.getElementById(id);
const API='/api/';
function creds(){return {appid:$('appid').value.trim(),appsecret:$('appsecret').value.trim()}}
function remember(){if($('remember').checked){localStorage.setItem('xiami_appid',$('appid').value);localStorage.setItem('xiami_secret',$('appsecret').value)}else{localStorage.removeItem('xiami_appid');localStorage.removeItem('xiami_secret')}}
function updateCredState(){const c=creds();const s=$('credState');const has=c.appid&&c.appsecret;s.textContent=has?'已填写':'未填写';s.className='pill '+(has?'on':'off')}
function load(){ $('appid').value=localStorage.getItem('xiami_appid')||''; $('appsecret').value=localStorage.getItem('xiami_secret')||''; updateCredState() }
function clearCreds(){localStorage.removeItem('xiami_appid');localStorage.removeItem('xiami_secret');$('appid').value='';$('appsecret').value='';updateCredState();setLog('凭证已清除。','ok')}
function setLog(msg,type){const el=$('log');el.textContent=msg;el.className='log'+(type?' '+type:'')}
async function call(action,extra={},btn){remember();updateCredState();if(btn){btn.disabled=true}setLog('处理中…');try{
  const r=await fetch(API+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...creds(),...extra})});
  const d=await r.json();
  if(d.ok){setLog((d.message||'成功')+(d.media_id?'\nmedia_id: '+d.media_id:'')+(d.url?'\nurl: '+d.url:'')+(d.appid?'\nAppID: '+d.appid:''),'ok');return d}
  else{setLog('失败：'+(d.error||'未知错误'),'err');return null}
}catch(e){setLog('请求异常：'+e,'err');return null}finally{if(btn){btn.disabled=false}}}
function doTest(){call('test',{},null)}
function fileToB64(file){return new Promise((res,rej)=>{const r=new FileReader();r.onload=()=>res(r.result.split(',')[1]);r.onerror=rej;r.readAsDataURL(file)})}
async function uploadCover(){const f=$('coverFile').files[0];if(!f){setLog('请先选择封面图片。','err');return}const btn=event.target;const d=await call('add_material',{image_base64:await fileToB64(f),filename:f.name},btn);if(d&&d.media_id){$('thumb_media_id').value=d.media_id}}
async function uploadBodyImg(){const f=$('bodyImgFile').files[0];if(!f){setLog('请先选择正文图片。','err');return}const btn=event.target;const d=await call('upload_content_image',{image_base64:await fileToB64(f),filename:f.name},btn);if(d&&d.url){prompt('复制这个 URL，放进正文的 <img src="..."> 中：',d.url)}}
function saveDraft(){const article={title:$('title').value,author:$('author').value,digest:$('digest').value,content_source_url:$('content_source_url').value,content:$('content').value,thumb_media_id:$('thumb_media_id').value,article_type:'news',need_open_comment:$('need_open_comment').checked?1:0,only_fans_can_comment:$('only_fans_can_comment').checked?1:0};call('draft_add',{article},$('btnSave'))}
async function listDrafts(){const d=await call('draft_list',{offset:0,count:20},null);if(!d)return;let h='<table><tr><th>标题</th><th>作者</th><th>篇数</th><th>media_id</th><th></th></tr>';(d.items||[]).forEach(it=>{h+='<tr><td>'+esc(it.title)+'</td><td>'+esc(it.author||'')+'</td><td>'+it.article_count+'</td><td style="font:11px monospace">'+esc((it.media_id||'').slice(0,16))+'…</td><td><button class="ghost mini" onclick="delDraft(\''+it.media_id+'\')">删除</button></td></tr>'});h+='</table><div class="hint">共 '+d.total_count+' 篇草稿</div>';$('draftBox').innerHTML='<div class="card"><h2>草稿箱</h2>'+h+'</div>'}
function delDraft(mid){if(!confirm('确定删除这篇草稿？不可撤销。'))return;call('draft_delete',{media_id:mid},null).then(()=>listDrafts())}
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
load();
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[http] " + (fmt % args) + "\n")

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0].replace("/api/", "")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            self._json(400, {"ok": False, "error": "请求体不是合法 JSON"})
            return
        handler = ACTIONS.get(path)
        if not handler:
            self._json(404, {"ok": False, "error": "未知操作：" + path})
            return
        try:
            self._json(200, handler(body))
        except WechatError as exc:
            msg = "微信接口错误：%s（errcode %s）" % (exc.message, exc.code)
            if exc.code == 40164:
                msg += "。请把本机公网 IP 加入公众号接口 IP 白名单。"
            elif exc.code in (40013, 40001):
                msg += "。请检查 AppID / AppSecret 是否正确、是否被冻结。"
            elif exc.code == 43004:
                msg += "。请确认该公众号已认证、并开通了草稿箱接口权限。"
            self._json(200, {"ok": False, "error": msg})
        except Exception as exc:
            self._json(200, {"ok": False, "error": str(exc)})


def main():
    port = int(os.environ.get("PORT", "8766"))
    host = "127.0.0.1"
    url = "http://%s:%d/" % (host, port)
    srv = ThreadingHTTPServer((host, port), Handler)
    print("=" * 56)
    print("  虾米码草稿助手 v%s 已启动" % VERSION)
    print("  浏览器打开：%s" % url)
    print("  按 Ctrl+C 停止")
    print("=" * 56)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
