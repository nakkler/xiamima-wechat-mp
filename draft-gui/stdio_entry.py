#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""虾米码公众号连接器 —— 自定义 MCP 的 stdio 入口。

WorkBuddy 通过 ~/.workbuddy/mcp.json 启动本脚本（stdio）。
本脚本从本机凭证文件读取 AppID/AppSecret 注入环境变量，然后复用连接器自带的
server.py（MCP JSON-RPC 逻辑），这样凭证不写进 mcp.json、不进版本库。

凭证文件：~/.workbuddy/xiami-ma-wechat-mp/credentials.json
可用同目录的「设置凭证.bat」交互式生成。
"""

import importlib.util
import json
import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CRED_FILE = Path.home() / ".workbuddy" / "xiami-ma-wechat-mp" / "credentials.json"
SERVER_PY = APP_DIR / "connector_server.py"


def load_credentials():
    try:
        with open(CRED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        appid = str(data.get("appid", "")).strip()
        secret = str(data.get("appsecret", "")).strip()
        if appid and secret:
            return appid, secret
    except Exception:
        pass
    return "", ""


def main():
    # 环境变量优先（便于手动覆盖），否则读凭证文件
    appid = os.environ.get("WECHAT_MP_APPID", "").strip()
    secret = os.environ.get("WECHAT_MP_APPSECRET", "").strip()
    if not (appid and secret):
        appid, secret = load_credentials()
    os.environ["WECHAT_MP_APPID"] = appid
    os.environ["WECHAT_MP_APPSECRET"] = secret
    os.environ.setdefault("WECHAT_MP_DATA_DIR", str(CRED_FILE.parent))

    if not SERVER_PY.exists():
        sys.stderr.write("[xiami] 缺少 connector_server.py：%s\n" % SERVER_PY)
        sys.exit(1)

    spec = importlib.util.spec_from_file_location("xiami_connector_server", SERVER_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.main()


if __name__ == "__main__":
    main()
