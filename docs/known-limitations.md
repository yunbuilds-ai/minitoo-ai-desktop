# Known limitations

- **Unsigned pre-release.** The Windows x64 portable executable is unsigned. Verify the ZIP with the release's SHA-256 file before extracting it.
- **Compatibility.** Hardware validation covers Divoom MiniToo on Windows 11 x64. Its 160 × 128 LCD receives static JPEGs via Classic Bluetooth RFCOMM channel 1. Other Divoom models and Windows releases are unverified. Native animations and precise brightness control are outside this release.
- **Audio.** USB Divoom Audio is the validated music path with concurrent LCD updates. A phone holding the Classic Bluetooth connection may prevent Windows from connecting. Pair and connect from Windows first.
- **Display recovery.** The screen uses a single sender and the newest pending image. Images outside the conservative JPEG budget are compressed or rejected. The device protocol has no transaction ID. An unusually late acknowledgement can be ambiguous. Reconnects are bounded and require a live Windows connection. A missing READY may require user action in Windows.
- **Quota and network.** Live readings require supported, separately installed official software, its signed-in account, and access to its service. Enabled sources query on normal startup, even during the wizard. Use `--demo` for an offline preview. Account groups and windows depend on the provider response. Antigravity groups can share a single quota. The app uses existing network settings, with optional existing proxy reuse for the Antigravity child process.
- **Pending validation.** Actual Windows sign-out/sign-in startup, system sleep and wake, and app-independent quota retrieval with both official desktops closed remain pending. See the full [validation report](validation.md).

## 已知限制

- **软件未签名。** Windows x64 便携 EXE 为预发行版。解压前可用同一次 Release 发布的 SHA-256 校验文件核对 ZIP。
- **兼容性。** 真机验收覆盖 Windows 11 x64 上的 Divoom MiniToo。160×128 LCD 通过 Classic Bluetooth RFCOMM 通道 1 接收静态 JPEG。其他型号与 Windows 版本尚未验证。本版提供静态画面。
- **音频。** 已验证的音乐并行方式为 USB Divoom Audio。手机占用 Classic 蓝牙时，Windows 可能无法连接，请先在 Windows 为设备完成配对和连接。
- **画面恢复。** 单一发送者处理最新待发图。超过 JPEG 预算时会压缩或拒绝。设备协议没有事务编号，特别晚的 ACK 可能得到不明确的归属。程序仅在 Windows 已连通时有限重连，缺少 READY 时可能需要在 Windows 手动恢复。
- **额度与网络。** 实时查询依赖单独安装的官方软件、已有官方登录和服务连通性。正常启动时已启用的源立即查询，向导期间也会查额。可用 `--demo` 离线预览。额度组和窗口以官方返回为准，Antigravity 可返回共享额度。本机网络配置由官方子进程继承，可为 Antigravity 单独选择复用已有代理。
- **待验证。** 实际 Windows 注销登录自启、整机休眠唤醒、两个官方客户端完全退出后的查额有待验证。 [真机验收报告](validation.zh-CN.md)
