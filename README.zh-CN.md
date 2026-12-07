# MiniToo 桌面伴侣

[English](README.md)

[下载 v1.0.0-rc.2](https://github.com/yunbuilds-ai/minitoo-ai-desktop/releases/tag/v1.0.0-rc.2) · [真机验收报告](docs/validation.zh-CN.md) · [已知限制](docs/known-limitations.md#已知限制)

面向 **Divoom MiniToo** 的非官方 Windows 桌面软件，可在音响 LCD 或电脑预览中显示 AI 额度、硬件状态、日期时间和本地图片。

![桌面界面截图，额度是明确标注 DEMO 的虚构数据](docs/demo.png)

## 快速上手

1. 核对 SHA-256，将 Windows x64 ZIP 整体解压，运行 `MiniToo-Desktop-Companion.exe`。程序为未签名便携版，解压目录包含所需运行库，无需另行安装 Python。
2. 在 Windows 蓝牙设置配对并连接 **Divoom MiniToo-Audio**，在向导里选中设备。没有设备也可使用本地预览。
3. 安装并登录所需的官方 [Codex 桌面端或 CLI](https://developers.openai.com/codex/cli/) 或 [Antigravity CLI](https://antigravity.google/docs/cli/install/)。如果没有自动识别，可在设置里选中已安装的 EXE。
4. 分别勾选额度数据源和 LCD 页面。预览后点击 **确认首次上屏**。可以调整排序、停留时间和轮播，也可只启用一页。暂停、继续、退出可从托盘操作。

首次正常启动时，已启用的额度源会随程序启动查询，设置向导打开期间也是如此。查询无需蓝牙连接。点击 **确认首次上屏** 后才会向选定屏幕发送图像。若只想预览界面，可运行 `MiniToo-Desktop-Companion.exe --demo`，演示模式不会查询真实额度或连接蓝牙。

RC2 默认固定显示合并额度页。额度默认每 60 秒读取。可见内容或页面发生变化，或用户手动刷新时，才会发送新图。单独变化的采样时间不会触发 LCD 更新。按 F5 可刷新当前页。硬件状态在设置中有独立刷新间隔，自动轮播可按需开启。

## 额度与网络

Codex 通过官方 App Server 的 `account/rateLimits/read` 查询已登录账号。程序按官方返回的额度桶和窗口显示数据。Antigravity 使用官方 CLI 的 `agy usage --json`，兼容性检查会提示旧版本升级。Antigravity 的共享组按原组显示。只要还有一个 Antigravity 组或未来组发现被启用，程序就会执行一次账号级查询。全部关闭即可停止其查询。

软件只保存本机配置。真实额度查询复用官方登录，无需输入 API Key。应用没有遥测，不发起 AI 推理请求。回包未知、过期或出错时，界面会显示相应状态和已有采样时间。可选的本地代理复用只影响 Antigravity CLI 子进程。

## 蓝牙和音乐

兼容目标为在 Windows 11 x64 上验证的 Divoom MiniToo。屏幕传输通过 Classic RFCOMM Channel 1，以 160×128 静态 JPEG 显示。推荐把音乐从 Windows 的 USB **Divoom Audio** 输出播放。手机占用 Classic 连接时，先由用户选择连接方式。分块补发达到上限或最终确认缺失时，程序丢弃当前未确认画面。如果 Windows 仍连接设备，屏幕通道可重开一次，等待下一张新画面。缺少 READY 或恢复失败时，需要用户在 Windows 检查连接。

[真机验收报告](docs/validation.zh-CN.md) 记录了实际设备测试及待验证的 Windows 会话场景。 [已知限制](docs/known-limitations.md#已知限制)

## 卸载和回滚

先从托盘退出。用 `MiniToo-Desktop-Companion.exe --unregister` 确认清理本程序的自启快捷方式和设置，然后删除解压目录。要回滚，使用此前独立保留的解压目录。程序的清理范围为自身设置和快捷方式，保留本地图片与官方客户端。

## 构建

在 Windows x64 上安装 CPython 3.12.10 后运行 `powershell -ExecutionPolicy Bypass -File .\build.ps1`。脚本创建独立构建环境、锁定依赖并生成 ZIP、SHA-256 和第三方许可文件。ZIP 时间戳随构建时间变化。

RC2 使用独立的本机配置与启动快捷方式。 [第三方许可](THIRD_PARTY_NOTICES.md) · [安全报告](SECURITY.md) · [参与贡献](CONTRIBUTING.md)
