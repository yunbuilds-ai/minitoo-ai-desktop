# Third-party notices

The application source is licensed under MIT. The Windows build collects notices from its actual dependencies under `third-party-licenses`.

| Component | Terms and source |
| --- | --- |
| CPython and standard library | [PSF and accompanying third-party terms](https://docs.python.org/3.12/license.html), from the Windows Python installation |
| Tcl and Tk 8.6.15 | [Tcl terms](https://github.com/tcltk/tcl/blob/core-8-6-15/license.terms) and [Tk terms](https://github.com/tcltk/tk/blob/core-8-6-15/license.terms) |
| OpenSSL 3.0.16 from CPython | [Apache-2.0](https://github.com/openssl/openssl/blob/openssl-3.0.16/LICENSE.txt) |
| libffi 3.4.4 from CPython | [MIT-style terms](https://github.com/libffi/libffi/blob/v3.4.4/LICENSE) |
| zlib 1.3.1 from CPython | [zlib license](https://github.com/madler/zlib/blob/v1.3.1/LICENSE) |
| Pillow | [MIT-CMU and native library notices](https://github.com/python-pillow/Pillow/blob/main/LICENSE) from the pinned wheel |
| psutil | [BSD-3-Clause](https://github.com/giampaolo/psutil/blob/master/LICENSE) |
| pywin32 | [Python/PSF-family terms](https://github.com/mhammond/pywin32/blob/main/win32/License.txt) as distributed in the pinned wheel |
| PyInstaller bootloader | [GPL-2.0-or-later with the application-bundling exception](https://pyinstaller.org/en/stable/license.html) |
| Microsoft Visual C++ runtime | Unmodified x64 `VCRUNTIME140.dll` and `VCRUNTIME140_1.dll` supplied with the CPython runtime, subject to the [Microsoft runtime terms](https://visualstudio.microsoft.com/license-terms/vs2022-cruntime/) and [redistribution guidance](https://learn.microsoft.com/en-us/cpp/windows/determining-which-dlls-to-redistribute). |

Portions of the binary package are copyright © 2026 The FreeType Project (https://freetype.org). All rights reserved. The JPEG implementation is based in part on the work of the Independent JPEG Group. The Pillow wheel's complete native codec notices accompany the binary.

## Protocol references

The MiniToo wire format was cross-checked with [alphafornow's protocol notes](https://gist.github.com/alphafornow/8d38848adf9be12d0f9dc7700dff5e21/), [alvinunreal's protocol research](https://github.com/alvinunreal/divoom-minitoo-osx), and [MiniToo Pixeldeck](https://github.com/Zhaibin-Cui/minitoo-pixeldeck/blob/main/docs/protocol.md). Pixeldeck is [MIT](https://github.com/Zhaibin-Cui/minitoo-pixeldeck/blob/main/LICENSE), copyright 2026 Zhaibin-Cui and contributors. The Windows implementation carries forward the companion's own framing, checksums, device-request state machine and Winsock transport. These projects provided wire-format reference material. The packages contain no files or code copied from those three references.

Codex and Antigravity are separate, user-installed products. The package uses system fonts at runtime. Provider and Divoom names identify compatibility.
