# 虾米码公众号连接器

本目录是虾米码公众号连接器的**唯一源码目录**。以后所有代码修改都直接改这里，改完从 `mcp/` 安装到 WorkBuddy 即可生效。

## 子目录说明

| 子目录 | 模式 | 作用 |
|---|---|---|
| `mcp/` | 本地自定义 MCP（当前使用） | 注册进 WorkBuddy 的本地连接器。`connector_server.py` 是 MCP 本体（10 个工具：草稿箱、素材、后台数据），`stdio_entry.py` 读凭证后启动它；`安装到WorkBuddy.py` 负责注册和信任，`设置凭证.py/.bat` 设置 AppID/AppSecret，`连接器安装说明.md` 是详细说明。 |
| `local/` | 本地网页版 | 不依赖 WorkBuddy 的浏览器草稿助手。`app.py` 单文件零依赖，双击 `启动.bat` 后打开 `http://127.0.0.1:8766/`。 |
| `cloud/` | 云端 HTTP MCP | 云端部署版 `server.py`，通过 HTTP header 注入凭证，供线上托管使用。 |
| `deploy/` | 独立服务器部署 | 把 `cloud/server.py` 部署到自有服务器的一键脚本 `deploy.sh`（Nginx + HTTPS + systemd），配 `README.md` 使用说明。 |
| `connector-package/` | 开放平台上架包 | 提交 WorkBuddy 开放平台审核的连接器包：元数据、MCP 配置、凭证 schema、图标、技能说明。 |
| `plugin/` | 早期插件格式 | 最初按插件市场规范做的版本，保留作参考，当前不使用。 |

> 注：`cloud/server.py` 与 `deploy/server.py` 内容相同，后者是随部署包附带的一份。

## 改完代码后如何安装到 WorkBuddy

1. 修改 `mcp/` 下的源码（如 `connector_server.py`）。
2. 重新安装（会更新 `~/.workbuddy/mcp.json` 指向本目录并预置信任）：

   ```bash
   "C:\Program Files\Python38\python.exe" E:\0.ai\xiami-ma-wechat-mp\mcp\安装到WorkBuddy.py
   ```

   建议固定用 `C:\Program Files\Python38\python.exe` 运行，与现有配置保持一致，避免信任 hash 变化。

3. **完全退出 WorkBuddy 再重开**，让 MCP 进程重新加载新代码。

凭证单独保存在 `~/.workbuddy/xiami-ma-wechat-mp/credentials.json`，不随源码走，无需重复填写；需要改凭证时双击 `mcp/设置凭证.bat`。

## 当前状态

- `mcp/` 已包含中文编码修复（stdio 按 UTF-8 字节流收发、输出纯 ASCII JSON，避免 Windows 下中文乱码/截断）。
- 卸载命令：`安装到WorkBuddy.py --uninstall`（保留凭证文件）。
