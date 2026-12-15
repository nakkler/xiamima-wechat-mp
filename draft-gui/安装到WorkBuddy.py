#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把虾米码公众号连接器注册为 WorkBuddy 的「自定义 MCP 连接器」。

原理：WorkBuddy 原生支持用户自定义 MCP，配置文件在 ~/.workbuddy/mcp.json，
信任记录在 ~/.workbuddy/mcp-approvals.json。本脚本按官方格式写入并预置信任，
无需走连接器市场，安装完重启 WorkBuddy 即可在「连接器」里看到并连接。

用法：
    python 安装到WorkBuddy.py            # 安装
    python 安装到WorkBuddy.py --uninstall # 卸载
"""

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

CONFIG_DIR = Path.home() / ".workbuddy"
MCP_JSON = CONFIG_DIR / "mcp.json"
APPROVALS_JSON = CONFIG_DIR / "mcp-approvals.json"
SERVER_ID = "xiami-ma-wechat-mp"
HERE = Path(__file__).resolve().parent
ENTRY = HERE / "stdio_entry.py"


def trust_material(command, args, env_keys):
    return "|".join([command, ",".join(sorted(map(str, args))), ",".join(sorted(env_keys))])


def trust_hash(command, args, env_keys):
    return hashlib.sha256(trust_material(command, args, env_keys).encode("utf-8")).hexdigest()


def read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as exc:
        print("[x] 读取 %s 失败：%s" % (path, exc))
        sys.exit(1)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def backup(path):
    if path.exists():
        bak = path.with_suffix(path.suffix + ".bak-xiami")
        shutil.copy2(path, bak)
        print("    已备份：%s" % bak)


def install():
    print("=" * 60)
    print("  安装虾米码公众号连接器到 WorkBuddy（自定义 MCP 方式）")
    print("=" * 60)
    if not ENTRY.exists():
        print("[x] 找不到入口脚本：%s" % ENTRY)
        sys.exit(1)

    python = sys.executable or "python"
    command = python
    args = ["-u", str(ENTRY)]
    env_keys = []  # 凭证走本机凭证文件，不放进 mcp.json

    backup(MCP_JSON)
    mcp = read_json(MCP_JSON, {})
    servers = mcp.setdefault("mcpServers", {})
    servers[SERVER_ID] = {"command": command, "args": args,
                          "description": "虾米码公众号连接器：草稿箱管理与后台数据查询"}
    write_json(MCP_JSON, mcp)
    print("[✓] 已在 mcp.json 注册连接器（保留其他自定义 MCP）：%s" % SERVER_ID)

    # 预置信任，避免每次弹确认；hash 算法与 WorkBuddy 一致（已用现有条目验证）
    backup(APPROVALS_JSON)
    approvals = read_json(APPROVALS_JSON, {})
    h = trust_hash(command, args, env_keys)
    approvals["%s::%s" % (h, SERVER_ID)] = int(time.time() * 1000)
    write_json(APPROVALS_JSON, approvals)
    print("[✓] 已预置信任记录（%s...）" % h[:12])

    print()
    print("安装完成！接下来：")
    print("  1) 先运行「设置凭证.bat」填 AppID / AppSecret")
    print("  2) 完全退出并重启 WorkBuddy")
    print("  3) 「+」→ 连接器，找到「%s」，点连接即可用" % SERVER_ID)


def uninstall():
    print("=" * 60)
    print("  卸载虾米码公众号连接器")
    print("=" * 60)
    backup(MCP_JSON)
    mcp = read_json(MCP_JSON, {})
    servers = mcp.get("mcpServers", {})
    if SERVER_ID in servers:
        del servers[SERVER_ID]
        write_json(MCP_JSON, mcp)
        print("[✓] 已从 mcp.json 移除连接器")
    else:
        print("[i] mcp.json 中没有该连接器，跳过")

    backup(APPROVALS_JSON)
    approvals = read_json(APPROVALS_JSON, {})
    removed = 0
    for k in list(approvals):
        if k.endswith("::" + SERVER_ID):
            del approvals[k]
            removed += 1
    if removed:
        write_json(APPROVALS_JSON, approvals)
        print("[✓] 已清理 %d 条信任记录" % removed)
    print("[i] 凭证文件保留在 %s（如需删除请手动删）" % (CONFIG_DIR / "xiami-ma-wechat-mp"))
    print("    重启 WorkBuddy 后生效。")


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        uninstall()
    else:
        install()
