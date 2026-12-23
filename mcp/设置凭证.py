#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交互式设置公众号凭证，保存到本机 ~/.workbuddy/xiami-ma-wechat-mp/credentials.json。"""

import getpass
import json
import os
import stat
from pathlib import Path

CRED_DIR = Path.home() / ".workbuddy" / "xiami-ma-wechat-mp"
CRED_FILE = CRED_DIR / "credentials.json"


def main():
    print("=" * 56)
    print("  设置公众号凭证（虾米码公众号连接器）")
    print("=" * 56)
    print("在公众号后台 → 设置与开发 → 基本配置 → 公众号开发信息 获取 AppID / AppSecret")
    print()

    if CRED_FILE.exists():
        try:
            old = json.load(open(CRED_FILE, encoding="utf-8"))
            a = old.get("appid", "")
            print("当前已保存 AppID：%s****%s" % (a[:6], a[-4:] if len(a) > 10 else ""))
        except Exception:
            pass

    appid = input("请输入 AppID: ").strip()
    secret = getpass.getpass("请输入 AppSecret（输入不显示）: ").strip()
    if not appid or not secret:
        print("[x] AppID / AppSecret 不能为空，已取消。")
        return

    CRED_DIR.mkdir(parents=True, exist_ok=True)
    with open(CRED_FILE, "w", encoding="utf-8") as f:
        json.dump({"appid": appid, "appsecret": secret}, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(CRED_FILE, stat.S_IRUSR | stat.S_IWUSR)  # 仅当前用户可读写
    except Exception:
        pass

    print()
    print("[✓] 凭证已保存到：%s" % CRED_FILE)
    print("    该文件只保存在本机，连接器从内存读取，不会上传到任何地方。")
    print("    首次使用请确认本机公网 IP 已加入公众号接口 IP 白名单。")


if __name__ == "__main__":
    main()
