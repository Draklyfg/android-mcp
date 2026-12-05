# 更新日志

[English](CHANGELOG.md) | **简体中文**

本项目所有值得记录的变更都写在这里。格式参考
[Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循
[语义化版本](https://semver.org/lang/zh-CN/)。

## [0.1.0] - 2026-12-05

首个版本。

### 新增

- 基于官方 `mcp` Python SDK 的 MCP 服务器，走 stdio 传输。可通过
  `android-mcp` 命令或 `python -m android_mcp` 启动。
- 设备类工具：`list_devices` 和 `get_device_info`（型号、厂商、
  Android 版本、SDK 等级、构建 ID、电量）。找不到 `adb` 时，
  `list_devices` 返回空列表并附带说明，不会直接崩掉。
- 屏幕类工具：`screenshot` 以 PNG 图片形式返回当前屏幕；
  `dump_ui_tree` 把 uiautomator 层级渲染成紧凑的文本树，包含简短的
  类名和资源 ID、边界坐标，以及 `[clickable]`、`[disabled]` 等标记，
  最多输出 500 个节点。
- 输入类工具：`tap`、`swipe`、`press_key`（支持按键名或数字键码），
  以及 `input_text`——shell 元字符会被转义，空格编码为 `%s`，
  换行直接拒绝。
- 应用类工具：`launch_app`、`list_packages`（可只列第三方应用）、
  `install_apk`、`uninstall_package`。包名在下发到设备之前会先校验。
- `logcat`：返回最后 1–1000 行日志，可按子串过滤。
- `shell_readonly`：刻意做得很小的只读命令入口。白名单只有
  `getprop [name]`、`dumpsys battery`、`df [path]`、`ps [-A|-e]`；
  每个 token 都做字符检查，不在名单里的命令在到达设备之前就会被拒绝。
- ADB 封装层只拼参数列表，从不拼 shell 字符串。每次调用都有超时
  （默认 30 秒，截图和 logcat 60 秒，安装 180 秒），捕获的输出上限
  4 MiB。连接了多台可用设备时必须显式指定序列号，命令不会发错设备。
- 测试套件（52 个测试），不需要真机，跑在一个假的 `adb` 可执行文件
  之上；其中包含一个端到端测试，会以 stdio 方式启动服务器并用真实
  MCP 客户端调用它。
