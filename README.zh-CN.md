# android-mcp

[![CI](https://github.com/Draklyfg/android-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Draklyfg/android-mcp/actions/workflows/ci.yml)

[English](README.md) | **简体中文**

一个 [MCP](https://modelcontextprotocol.io)（Model Context Protocol，模型上下文协议）服务器，让 AI 客户端能通过 ADB 操作 Android 设备：列出设备、查看屏幕、读取 UI 层级、点按与滑动、输入文字、管理应用、抓取日志。

服务器通过 Android platform-tools 里的标准 `adb` 与设备通信。它从不拼凑 shell 字符串：每一次 adb 调用都是带超时、输出有上限的参数列表；当连接了多台设备时，针对某台设备的命令始终携带明确的序列号。

## 环境要求

- Python 3.11+
- Android platform-tools（`adb`）已加入 PATH，或通过 `ADB_PATH` 环境变量指明位置
- 一台已启用 USB 调试的设备或模拟器

## 安装

```bash
pip install .
```

开发环境：

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## 运行

```bash
android-mcp            # 控制台脚本
python -m android_mcp  # 等价写法
```

服务器通过 stdio 讲 MCP 协议。客户端配置示例（适用于以子进程方式启动服务器的 MCP 客户端）：

```json
{
  "mcpServers": {
    "android": {
      "command": "android-mcp",
      "env": { "ADB_PATH": "/path/to/platform-tools/adb" }
    }
  }
}
```

## 工具一览

| 工具 | 说明 |
| --- | --- |
| `list_devices` | adb 可见的设备，含状态与型号。当 adb 缺失时返回空列表加一条错误信息，而不是直接报错失败。 |
| `get_device_info` | 型号、厂商、Android 版本、SDK、构建 ID、电量。 |
| `screenshot` | 当前屏幕的 PNG 截图。 |
| `dump_ui_tree` | UI 层级，紧凑的文本树形式（类名、文字、id、边界，以及 `[clickable]` 等标志）。 |
| `tap` | 在指定像素坐标点按。 |
| `swipe` | 在两点之间滑动，可指定时长。 |
| `press_key` | 按键，支持按键名（`HOME`、`BACK`、`ENTER`、`POWER`、`DPAD_UP`……）或数字键码。 |
| `input_text` | 向当前聚焦的输入框按原文输入文字（包括百分号）。换行、制表符等控制字符不受支持。 |
| `launch_app` | 按包名启动应用。 |
| `list_packages` | 已安装的包，可只看第三方应用。 |
| `install_apk` | 安装本地 APK（`adb install -r`）。 |
| `uninstall_package` | 按包名卸载应用。 |
| `logcat` | 最近 N 行日志（1–1000），可按子字符串过滤。 |
| `shell_readonly` | 从严格白名单里执行一条只读命令：`getprop [name]`、`dumpsys battery`、`df [path]`、`ps [-A\|-e\|-ef\|-a]`。超过 512 个字符的命令、以及其余一切不在白名单里的命令，在到达设备之前就会被拒绝。 |

大多数工具都接受可选的 `serial` 参数。只连接了一台可用设备时会自动选中；有多台时必须给出序列号，确保命令目标永远明确、不产生歧义。

## 安全说明

- `shell_readonly` 是唯一的自由形式命令入口，而且刻意做得很小：每个 token 都做字符检查（不允许 shell 元字符），参数按每条命令分别约束。
- 启动/卸载用的包名会按标准包名语法校验。
- 文字输入按原文打出：空格走 Android 的 `%s` 编码，百分号原样传递
  （AOSP 并不把 `%%` 当作转义），文本中字面的 `%s` 会被拆成两次
  `input text` 调用，以免被误读成空格。换行、制表符等控制字符会被
  拒绝，因为 `input text` 没有它们的编码方式。
- 所有 adb 调用都有超时（默认 30 秒，安装更久）。输出在流入的同时
  就受上限约束——普通命令 4 MiB、截图 32 MiB——任一流超限进程立刻
  被停掉，失控的命令不会把内存撑爆。
- 截图会校验完整性（PNG 签名加末尾的 IEND 块）；截断的截图是错误，
  不会当作图片返回。
- UI 转储在设备上每次调用使用唯一的临时文件，并发的转储不会互相
  覆盖或删掉对方的输出。

## 开发

```bash
.venv/bin/python -m pytest
```

测试套件不需要真机：它针对一个假的 `adb` 可执行文件（`tests/fake_adb.py`）运行，该假 adb 提供预置的设备、属性、截图、UI 转储和日志；套件还包含一个端到端测试，会通过 stdio 真正拉起服务器，并用真实的 MCP 客户端调用它的工具。

## 许可证

MIT — 见 [LICENSE](LICENSE)。
