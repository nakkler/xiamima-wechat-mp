# 虾米码公众号连接器 —— 独立服务器部署包

这套脚本把公众号 MCP 服务部署到**你自己的云服务器**上，得到干净的 `https://你的域名/mcp` 地址，
供 WorkBuddy 连接器（或开放平台上架）使用。零第三方 Python 依赖，只需 Python3 + Nginx + Certbot。

## 为什么需要它

WorkBuddy 连接器的公网 MCP 端点要求是**干净的 HTTPS 地址**（`https://域名/mcp`，
凭证通过 HTTP 头注入）。之前用的沙箱托管地址带 `?sharecode=` 分享门，不适合正式连接器。
用自己的服务器 + 域名就没有这个问题。

## 目录内容

| 文件 | 作用 |
|---|---|
| `deploy.sh` | 一键部署脚本（幂等，可重复运行） |
| `server.py` | MCP 服务端（streamable-http，10 个工具） |

## 你需要准备的三样东西

1. **一台 Linux 云服务器**：Ubuntu / Debian / CentOS / RHEL 均可，有**固定公网 IP**。
   国内阿里云/腾讯云轻量服务器约 ¥60–100/月起；境外可用任意 VPS。
2. **一个域名**： example.com 之类，把它的 **A 记录解析到上面那台服务器的公网 IP**。
   （`mcp.example.com` 这种子域名也可以。国内服务器域名需备案才能用 80/443。）
3. **安全组放行 80 和 443 端口**（云厂商控制台里设置）。

## 一键部署

把这两个文件（`deploy.sh` 和 `server.py`）传到服务器同一个目录，例如 `/root/xiami/`，然后：

```bash
# 上传到服务器（在你本机执行，把 IP 换成你的服务器）
scp deploy.sh server.py root@你的服务器IP:/root/xiami/

# 登录服务器
ssh root@你的服务器IP

# 进入目录并赋可执行权限
cd /root/xiami && chmod +x deploy.sh

# 一键部署：参数依次是 域名、邮箱、内部端口(可省略，默认 8765)
sudo bash deploy.sh mcp.example.com admin@example.com 8765
```

脚本会自动完成：

- 安装 python3 / nginx / certbot
- 把 `server.py` 放到 `/opt/xiami-mcp/`，用 systemd 守护（开机自启、崩溃自动重启），
  且**只绑定 127.0.0.1**，不直接暴露公网
- 配置 Nginx 反向代理 `/mcp` 和 `/health`
- 申请 Let's Encrypt 免费 HTTPS 证书（自动续期）
- HTTP 自动跳转 HTTPS
- 本地 + 公网双重自测

看到 `部署完成！` 和如下地址即成功：

```
MCP 端点:  https://mcp.example.com/mcp
健康检查:  https://mcp.example.com/health
```

部署脚本**可重复运行**：改配置、续期证书、更新 server.py 后重跑即可。

## 部署后必做的两件事

### 1. 公众号接口 IP 白名单

微信要求调用 API 的服务器 IP 必须在白名单里，否则报 `errcode 40164`。

- 进入「微信公众平台 → 设置与开发 → 基本配置 → IP 白名单」
- 把你服务器的**固定公网 IP**（部署脚本结尾会打印）填进去
- AppSecret 若被冻结需先解冻

### 2. 把 MCP 地址填回连接器配置

在连接器的 `mcp.json` 里把 url 改成你的域名（凭证注入的 headers 保持不变）：

```json
{
  "mcpServers": {
    "wechat-mp": {
      "type": "streamable-http",
      "url": "https://mcp.example.com/mcp",
      "headers": {
        "X-WeChat-AppId": "${WECHAT_MP_APPID}",
        "X-WeChat-AppSecret": "${WECHAT_MP_APPSECRET}"
      }
    }
  }
}
```

用户在授权表单填的 AppID / AppSecret 会由 WorkBuddy 注入到这两个 HTTP 头，
服务端按凭证哈希隔离缓存 access_token（内存态，不落盘），**不在服务器上保存任何密钥**。

## 常用运维命令

```bash
systemctl status xiami-mcp                 # 查看服务状态
journalctl -u xiami-mcp -f                 # 实时日志
systemctl restart xiami-mcp                # 重启服务
nginx -t && systemctl reload nginx         # 校验并重载 Nginx
curl https://mcp.example.com/health        # 公网健康检查
certbot renew --dry-run                    # 检查证书续期
```

## 验证工具是否齐全

```bash
curl -s -X POST https://mcp.example.com/mcp \
  -H 'Content-Type: application/json' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python3 -m json.tool
```

应返回 10 个工具：`wmp_check_connection`、`wmp_upload_content_image`、`wmp_add_material`、
`wmp_draft_add`、`wmp_draft_list`、`wmp_draft_get`、`wmp_draft_update`、`wmp_draft_delete`、
`wmp_draft_count`、`wmp_datacube_query`。

## 安全说明

- 服务端只监听 127.0.0.1，公网只能经 Nginx + HTTPS 访问，无法绕过 TLS。
- 凭证随每次请求从头传入，服务端不落盘、不写日志；日志只记录 IP 和请求路径。
- systemd 以 `www-data` 低权限用户运行，并启用了 `NoNewPrivileges` / `ProtectSystem` 加固。
- 图片上传走 base64 / URL（云端读不到本地文件），`client_max_body_size` 已放宽到 20m。

## 故障排查

| 现象 | 排查 |
|---|---|
| 证书申请失败 | 确认域名 A 记录已生效、80 端口可从公网访问（`curl http://域名/` 应通） |
| 域名无法访问 | 检查安全组/防火墙 80、443；`nginx -t`；`systemctl status nginx` |
| 报 40164 | 服务器公网 IP 未加入公众号白名单 |
| 服务起不来 | `journalctl -u xiami-mcp -n 50` 看日志；确认 `/opt/xiami-mcp/server.py` 存在 |
| 工具调用超时 | 检查服务器能否访问 `api.weixin.qq.com`（部分网络需配置出口） |
