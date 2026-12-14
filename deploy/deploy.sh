#!/usr/bin/env bash
# ============================================================
# 虾米码公众号连接器 —— 独立服务器一键部署脚本
#
# 作用：把同目录下的 server.py 部署为一台公网 HTTPS 上的
#       MCP streamable-http 服务，供 WorkBuddy 连接器 / 开放平台使用。
#
# 用法：
#   sudo bash deploy.sh 域名 邮箱 [内部端口]
# 例：
#   sudo bash deploy.sh mcp.example.com admin@example.com 8765
#
# 前置条件：
#   1) 一台 Linux 云服务器（Ubuntu/Debian/CentOS/RHEL），有固定公网 IP
#   2) 一个域名，A 记录已解析到这台服务器
#   3) 安全组 / 防火墙放行 80 和 443 端口
#   4) 以 root 运行（或具备 sudo）
#
# 部署完成后得到干净的 MCP 地址： https://域名/mcp
# 重复运行本脚本是安全的（幂等）。
# ============================================================
set -Eeuo pipefail

# ---------- 颜色 & 日志 ----------
if [ -t 1 ]; then
  C_RED=$'\033[31m'; C_GREEN=$'\033[32m'; C_YELLOW=$'\033[33m'; C_BLUE=$'\033[34m'; C_OFF=$'\033[0m'
else
  C_RED=''; C_GREEN=''; C_YELLOW=''; C_BLUE=''; C_OFF=''
fi
info()  { printf '%s[*]%s %s\n' "$C_BLUE" "$C_OFF" "$*"; }
ok()    { printf '%s[✓]%s %s\n' "$C_GREEN" "$C_OFF" "$*"; }
warn()  { printf '%s[!]%s %s\n' "$C_YELLOW" "$C_OFF" "$*"; }
die()   { printf '%s[x]%s %s\n' "$C_RED" "$C_OFF" "$*" >&2; exit 1; }
trap 'die "部署在第 $LINENO 行失败，请查看上方报错。"' ERR

# ---------- 参数 ----------
DOMAIN="${1:-}"
EMAIL="${2:-}"
PORT="${3:-8765}"

if [ -z "$DOMAIN" ]; then
  read -r -p "请输入域名（A 记录已指向本机，如 mcp.example.com）: " DOMAIN
fi
if [ -z "$EMAIL" ]; then
  read -r -p "请输入邮箱（Let's Encrypt 证书到期通知用）: " EMAIL
fi
[ -n "$DOMAIN" ] || die "域名不能为空"
[ -n "$EMAIL" ] || die "邮箱不能为空"
case "$PORT" in ''|*[!0-9]*) die "内部端口必须是数字，收到: $PORT";; esac
[ "$PORT" -ge 1024 ] && [ "$PORT" -le 65535 ] || die "内部端口需在 1024-65535 之间"

[ "$(id -u)" -eq 0 ] || die "请以 root 运行：sudo bash deploy.sh $DOMAIN $EMAIL $PORT"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -f "$SCRIPT_DIR/server.py" ] || die "未找到 $SCRIPT_DIR/server.py，请确认 server.py 与 deploy.sh 放在同一目录。"

APP_DIR="/opt/xiami-mcp"
SVC_NAME="xiami-mcp"
WEBROOT="/var/www/certbot"
NGINX_SITE="/etc/nginx/sites-available/$SVC_NAME"
LE_LIVE="/etc/letsencrypt/live/$DOMAIN"

info "配置：域名=$DOMAIN  邮箱=$EMAIL  内部端口=$PORT  安装目录=$APP_DIR"

# ---------- 1. 探测系统 & 安装依赖 ----------
info "检测操作系统..."
if [ -f /etc/os-release ]; then
  . /etc/os-release
  OS_ID="${ID:-unknown}"
  OS_LIKE="${ID_LIKE:-}"
else
  OS_ID="unknown"; OS_LIKE=""
fi
case "$OS_ID $OS_LIKE" in
  *debian*|*ubuntu*) PKG="apt" ;;
  *centos*|*rhel*|*fedora*|*rocky*|*almalinux*) PKG="yum" ;;
  *) warn "未识别的发行版（$OS_ID），尝试 apt；若失败请手动安装 python3 nginx certbot。" ; PKG="apt" ;;
esac
ok "包管理器：$PKG"

info "安装依赖（python3 / nginx / certbot）..."
if [ "$PKG" = "apt" ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y python3 nginx certbot
else
  if command -v dnf >/dev/null 2>&1; then PKG="dnf"; fi
  $PKG install -y epel-release || true
  $PKG install -y python3 nginx certbot
fi
PY_BIN="$(command -v python3 || true)"
[ -n "$PY_BIN" ] || die "python3 安装失败"
ok "python3 = $PY_BIN"

# ---------- 2. 安装服务端文件 ----------
info "安装服务端到 $APP_DIR ..."
mkdir -p "$APP_DIR"
cp -f "$SCRIPT_DIR/server.py" "$APP_DIR/server.py"
chmod 644 "$APP_DIR/server.py"
ok "server.py 已就位"

# ---------- 3. systemd 守护服务（绑定 127.0.0.1，只经 Nginx 对外） ----------
info "创建 systemd 服务 $SVC_NAME.service ..."
cat >"/etc/systemd/system/$SVC_NAME.service" <<UNIT
[Unit]
Description=Xiami WeChat MP MCP Server (streamable-http)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=$APP_DIR
Environment=HOST=127.0.0.1
Environment=PORT=$PORT
ExecStart=$PY_BIN -u $APP_DIR/server.py
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ReadWritePaths=$APP_DIR

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
ok "systemd 单元已写入"

# ---------- 4. Nginx —— 第一阶段：仅 HTTP，用于证书验证 ----------
info "配置 Nginx（HTTP 阶段，用于申请证书）..."
mkdir -p "$WEBROOT"
chown -R www-data:www-data "$WEBROOT" 2>/dev/null || true
cat >"$NGINX_SITE" <<NGINX
server {
    listen 80;
    server_name $DOMAIN;

    location /.well-known/acme-challenge/ {
        root $WEBROOT;
    }

    location / {
        return 200 "xiami-mcp acme stage OK\n";
        add_header Content-Type text/plain;
    }
}
NGINX
if [ -d /etc/nginx/sites-enabled ]; then
  ln -sf "$NGINX_SITE" "/etc/nginx/sites-enabled/$SVC_NAME"
  # 移除可能冲突的默认站点
  rm -f /etc/nginx/sites-enabled/default
elif [ -d /etc/nginx/conf.d ]; then
  ln -sf "$NGINX_SITE" "/etc/nginx/conf.d/$SVC_NAME.conf"
else
  die "找不到 Nginx 站点目录（sites-enabled / conf.d）"
fi
nginx -t
systemctl enable nginx >/dev/null 2>&1 || true
systemctl restart nginx
ok "Nginx HTTP 阶段已启动"

# ---------- 5. 申请 Let's Encrypt 证书 ----------
if [ -f "$LE_LIVE/fullchain.pem" ]; then
  ok "证书已存在，跳过申请：$LE_LIVE"
else
  info "向 Let's Encrypt 申请证书（可能需要几十秒）..."
  certbot certonly --webroot -w "$WEBROOT" -d "$DOMAIN" \
    --non-interactive --agree-tos -m "$EMAIL" \
    --deploy-hook "systemctl reload nginx" \
    --preferred-challenges http
  [ -f "$LE_LIVE/fullchain.pem" ] || die "证书申请失败，请检查：\n  1) 域名 A 记录是否指向本机\n  2) 80 端口是否可从公网访问\n  3) 邮箱是否有效"
  ok "证书申请成功"
fi

# ---------- 6. Nginx —— 第二阶段：HTTPS + 反向代理 ----------
info "配置 Nginx（HTTPS + 反代到 127.0.0.1:$PORT）..."
cat >"$NGINX_SITE" <<NGINX
server {
    listen 80;
    server_name $DOMAIN;
    location /.well-known/acme-challenge/ {
        root $WEBROOT;
    }
    location / {
        return 301 https://\$host\$request_uri;
    }
}

server {
    listen 443 ssl;
    server_name $DOMAIN;

    ssl_certificate     $LE_LIVE/fullchain.pem;
    ssl_certificate_key $LE_LIVE/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;

    # 图片走 base64，请求体可能较大
    client_max_body_size 20m;

    location /mcp {
        proxy_pass http://127.0.0.1:$PORT;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_buffering off;
        proxy_read_timeout 300s;
        proxy_send_timeout 300s;
    }

    location = /health {
        proxy_pass http://127.0.0.1:$PORT/health;
        access_log off;
    }

    location / {
        return 404;
    }
}
NGINX
nginx -t || die "Nginx HTTPS 配置校验失败"
systemctl reload nginx
ok "Nginx HTTPS 已生效"

# ---------- 7. 启动服务 ----------
info "启动并守护 MCP 服务..."
systemctl enable "$SVC_NAME" >/dev/null 2>&1 || true
systemctl restart "$SVC_NAME"
sleep 2
systemctl is-active --quiet "$SVC_NAME" || die "服务未启动，查看日志：journalctl -u $SVC_NAME -n 50"
ok "MCP 服务运行中"

# ---------- 8. 本地自测 ----------
info "本地自测（127.0.0.1:$PORT）..."
HEALTH="$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" || true)"
echo "$HEALTH" | grep -q '"status":"ok"' || die "健康检查未通过：$HEALTH"
TOOLS_JSON="$(curl -fsS --max-time 5 -X POST "http://127.0.0.1:$PORT/mcp" \
  -H 'Content-Type: application/json' \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' || true)"
TOOL_COUNT="$(printf '%s' "$TOOLS_JSON" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(len(d["result"]["tools"]))' 2>/dev/null || echo 0)"
[ "$TOOL_COUNT" -ge 10 ] || die "工具列表异常（期望 >=10，实际 $TOOL_COUNT）"
ok "健康检查通过 / 工具数=$TOOL_COUNT"

# ---------- 9. 公网自测 ----------
info "公网自测（https://$DOMAIN/health）..."
PUB_HEALTH="$(curl -fsS --max-time 15 "https://$DOMAIN/health" || true)"
echo "$PUB_HEALTH" | grep -q '"status":"ok"' || warn "公网健康检查未在 $DOMAIN 通过（证书/DNS/防火墙可能未就绪）"
[ -n "$PUB_HEALTH" ] && ok "公网响应：$PUB_HEALTH"

# ---------- 10. 输出结论 ----------
PUBLIC_IP="$(curl -fsS --max-time 8 ifconfig.me 2>/dev/null || curl -fsS --max-time 8 api.ipify.org 2>/dev/null || echo '未知')"
echo
echo "============================================================"
ok "部署完成！"
echo
echo "  MCP 端点（填到连接器的 mcp.json）:"
echo "    https://$DOMAIN/mcp"
echo
echo "  健康检查:"
echo "    https://$DOMAIN/health"
echo
echo "  服务管理:"
echo "    systemctl status $SVC_NAME"
echo "    journalctl -u $SVC_NAME -f"
echo "    nginx -t && systemctl reload nginx"
echo
echo "  ⚠ 公众号侧必做："
echo "    1) 把本机固定公网 IP（$PUBLIC_IP）加入公众号接口 IP 白名单"
echo "       （微信公众平台 → 设置与开发 → 基本配置 → IP白名单）"
echo "    2) AppSecret 若被冻结需先解冻；AppID/AppSecret 在连接器授权表单填写"
echo "    3) 证书由 certbot 自动续期；续期后会自动 reload nginx"
echo "============================================================"
