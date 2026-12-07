# Validation report for v1.0.0-rc.2

[简体中文](validation.zh-CN.md)

Hardware baseline: Divoom MiniToo with a 160 × 128 LCD, Windows 11 x64, Classic Bluetooth RFCOMM channel 1 for the display, and the Windows Divoom Audio USB output for music. The release keeps the same application code and packaged runtime as the hardware-tested candidate. The public screen capture is labeled DEMO, and the report contains only aggregate test measurements.

| Test | Result | Hardware evidence |
| --- | --- | --- |
| A. Fixed combined quota page with USB music | Pass | 3,607.755 seconds on one screen connection. Each provider returned 60 successful polls. Three visible changes were sent and acknowledged. The longest silent interval was two sampled seconds outside a transfer. |
| B. Deliberate content changes | Pass | 16 acknowledged updates covering 11 distinct images, including live quota, PC status, the clock, and a generated test pattern. Largest wire image was 4,338 bytes across 17 chunks. USB signal was present in all 34 sampled seconds overlapping transfers. |
| C. Quota and PC status rotation with USB music | Pass | 3,610.122 seconds on one screen connection. The device acknowledged 41 quota images and 40 PC status images. The client consumed 1,803 heartbeats. Zero chunk retries or transfer errors were observed. USB signal was present in all 172 sampled seconds overlapping transfers. |
| D. Screen reconnect | Pass, application scope | The test closed its own screen socket while Windows retained the device connection. A second physical RFCOMM connection sent and received a fresh ACK. The USB path remained active. |
| E. Portable EXE | Pass | The extracted EXE ran with isolated settings and received the device ACK for a live combined quota screen. The executable and its runtime files are byte-identical in the public ZIP. |

The first rotation run also reached 60 minutes of screen activity. The playback source was paused during that run, so only the separate rerun counts toward case C. USB evidence comes from Windows endpoint peak measurements sampled at 10 Hz. Brief silent samples outside transfers are included in the totals. This method does not measure acoustic quality or every short glitch.

## Regression and packaging

- The 22 Windows logic tests cover wire frames, split and coalesced reads, heartbeats, early completion replies, chunk retries, timeouts, reconnect guards, and timestamp-only LCD deduplication.
- Standalone official quota subprocesses returned live data using existing authenticated accounts. The companion issued no AI inference requests.
- The portable app passed launch checks using isolated settings, different extraction paths, no Python on PATH, and single-instance behavior. Startup shortcut generation and tray launch were exercised separately.
- Windows resume handling was exercised by injecting a resume event locally. This did not put the computer to sleep.
- Observed historical failures include a missing READY, a missing final ACK, and repeated chunk requests. Regression cases reproduce host parsing defects. Historical logs do not establish the cause of every device-side stop.

## Pending physical scenarios

| Scenario | Status |
| --- | --- |
| Startup after actually signing out of Windows and signing in again | Pending |
| Screen and app recovery after actual system sleep and wake | Pending |
| Live quota queries with both official desktop clients fully closed | Pending |
| Official account re-login and permission recovery | Pending |

[Known limitations](known-limitations.md) · [Project README](../README.md)
