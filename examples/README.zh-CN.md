# 示例

[English](README.md) | **简体中文**

## `mcp-client-config.json`

一份可以直接改来用的配置，把 android-mcp 注册到 MCP 客户端里。
大多数桌面 MCP 客户端都接受这种 `mcpServers` 结构：把这条配置加进
客户端的配置文件，重启客户端，服务器的工具就会出现在客户端的工具
列表里。

有两处要按你的环境改：

- **`command`**——当前写法假设 `android-mcp` 已经装好并且在 PATH
  里（在源码目录执行 `pip install .` 就会装好）。如果你是直接从
  源码跑，把 `command` 指向虚拟环境里的可执行文件，比如
  `/path/to/android-mcp/.venv/bin/android-mcp`；或者用
  `"command": "python", "args": ["-m", "android_mcp"]` 并选对
  解释器。
- **`ADB_PATH`**——Android platform-tools 里 `adb` 的路径。如果
  `adb` 已经在你的 PATH 里，整个 `env` 部分都可以删掉，服务器会
  自己找到它。如果客户端启动时环境很干净（GUI 应用经常不继承
  shell 的 PATH），就保留这一项。

连客户端之前，先手动确认一下环境没问题：

```bash
adb devices        # 你的设备或模拟器应该显示为 "device"
android-mcp        # 启动后在 stdio 上等待；Ctrl-C 停止
```

设备需要打开 USB 调试（或者用模拟器）。新主机第一次连接时，设备会
弹窗让你允许 USB 调试——那是 Android 自己的确认，android-mcp 不能、
也不应该绕过它。
