# MiniToo Desktop Companion

[简体中文](README.zh-CN.md)

[Download v1.0.0-rc.2](https://github.com/yunbuilds-ai/minitoo-ai-desktop/releases/tag/v1.0.0-rc.2) · [Validation report](docs/validation.md) · [Known limitations](docs/known-limitations.md)

An unofficial Windows companion for the **Divoom MiniToo**. It displays AI quotas, PC status, the clock, and your images on the MiniToo LCD or in a local desktop preview.

![Demo of the companion showing fabricated quota values marked DEMO](docs/demo.png)

## Quick start

1. Verify the SHA-256 checksum and extract the full Windows x64 ZIP to a folder where you have write access. Run `MiniToo-Desktop-Companion.exe` beside its bundled runtime folder. The portable program is unsigned. A separate Python installation is unnecessary.
2. In Windows Settings, pair and connect **Divoom MiniToo-Audio**. In the wizard, select the detected device or use local preview.
3. Install and sign in to the official [Codex app or CLI](https://developers.openai.com/codex/cli/) and [Antigravity CLI](https://antigravity.google/docs/cli/install/) for the quotas you want. The companion uses the official programs' existing login. Use Settings to specify an EXE if detection misses it.
4. Pick quota sources and pages independently. Preview first, then choose **Confirm first send**. Set the page order, dwell time, rotation and login startup in the app. A single selected page stays on screen. Pause, resume or quit from the tray.

On a normal first launch, the enabled quota sources start querying as soon as the app opens, including while the setup wizard is visible. A Bluetooth connection is optional for quota queries. **Confirm first send** authorizes sending to the selected LCD. For a preview with no live quota queries and no Bluetooth traffic, launch `MiniToo-Desktop-Companion.exe --demo`.

RC2 starts on the combined quota page and polls accounts every 60 seconds by default. It sends a new LCD image when visible content or the displayed page changes, or when you refresh manually. A newer fetch timestamp alone does not trigger a send. F5 forces a refresh of the current page. PC status has a separate interval in Settings, and rotation is opt-in.

## Quotas and privacy

Codex uses [App Server `account/rateLimits/read`](https://developers.openai.com/codex/app-server). The program renders reported buckets and window lengths, including weekly-only accounts. Antigravity uses the CLI's usage subcommand with JSON output and checks that the CLI supports it. A shared model group remains a single group. Gemini, Claude/GPT, and future groups can be selected. Antigravity has one account-level usage request for all selected groups. Disable every Antigravity group and future discovery to stop that request.

The app stores local settings. It performs quota reads through the official clients without submitting prompts or copying their credential stores. There is no application telemetry. Each result shows when it was checked, its reset time if supplied, and an expired or unavailable state where appropriate. Provider availability depends on the official clients, the signed-in account and its network. The optional existing Antigravity proxy setting only affects the child CLI process.

## Bluetooth and audio

The compatibility target is the MiniToo tested on Windows 11 x64. The transport uses Classic Bluetooth RFCOMM channel 1 and static 160×128 JPEGs. Pair the device in Windows first. For music during LCD updates, choose the MiniToo's **Divoom Audio USB** output. A phone holding the Classic link may prevent Windows from connecting. If a transfer runs out of chunk retries or misses its final acknowledgement, the app drops that image. It may reopen the screen socket once for a new image, and only while Windows already has an active connection. A missing READY or failed recovery requires attention in Windows.

The [validation report](docs/validation.md) describes the hardware tests and the Windows session scenarios that remain pending. See [known limitations](docs/known-limitations.md) for audio transport, network dependencies, and recovery behavior.

## Uninstall and rollback

Quit from the tray and disable login startup. To remove the companion's own settings and Startup shortcut, launch the EXE with `--unregister` and confirm. Delete the extracted folder afterward. Keep earlier versions in separate folders if you want to roll back. The uninstall action does not delete your images or modify either official client.

## Build from source

On Windows x64 with CPython 3.12.10, run `powershell -ExecutionPolicy Bypass -File .\build.ps1`. Build dependencies are pinned and isolated in the output directory. Build output includes the portable ZIP, separate SHA-256 file, and dependency notices. Build recipes are versioned. Machine-generated ZIP timestamps can differ across runs.

RC2 keeps its settings and Startup shortcut separate from the previous candidate. See [third-party notices](THIRD_PARTY_NOTICES.md), [security reporting](SECURITY.md), and [contributing](CONTRIBUTING.md) in the source package.
