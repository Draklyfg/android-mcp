# Security

**English** | [简体中文](SECURITY.zh-CN.md)

This server gives an MCP client real control over an Android device, so
its safety model is worth stating plainly: the goal is that a client can
do useful things with a phone, and nothing beyond that without the device
owner noticing.

## The device-safety model

- **There is no arbitrary shell tool.** The only free-form command
  surface is `shell_readonly`, which accepts four commands — `getprop`,
  `dumpsys battery`, `df`, and `ps` — with per-command argument limits.
  Every token is checked for shell metacharacters, and anything outside
  the allowlist is rejected before it reaches the device. This is a
  deliberate design decision, not a missing feature.
- **adb is never invoked through a shell.** All calls are argument lists
  built in code, so text coming from a client (a package name, a logcat
  filter, typed text) cannot smuggle in extra commands. `input_text`
  escapes what `adb shell input text` would otherwise interpret.
- **State-changing tools are explicit and narrow.** Installing or
  removing an app, launching a package, tapping the screen — each is its
  own tool with validated inputs, not a side effect of a general command
  runner. Package names are checked against the standard package-name
  grammar.
- **Commands cannot land on the wrong device.** With more than one
  usable device attached, tools require an explicit serial.
- **Output is bounded.** Every adb call has a timeout and captured
  output is capped at 4 MiB, so a misbehaving device or runaway log
  cannot exhaust the host.

What this does not protect against: a client you have configured and
trusted choosing to call the state-changing tools. android-mcp is a
local server — only connect clients you trust to operate your device,
the same way you would only hand your unlocked phone to someone you
trust.

## Reporting a problem

If you find a way for a client to exceed what the tools are supposed to
allow — an allowlist bypass, argument injection into an adb call, a way
to reach a device that was not selected — please report it privately
first: use the repository's **Security** tab and "Report a
vulnerability" on GitHub. If that is unavailable, open a regular issue
saying only that you have a safety report and would like a private
channel; do not post details in the issue.

Ordinary bugs (a tool failing, wrong output, a crash) are not security
issues — a normal GitHub issue is fine, and please strip device serials
and personal data from any logs you attach.
