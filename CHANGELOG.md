# Changelog

## v1.0.0-rc.2

- Use one bounded stream parser for both idle RFCOMM reads and active image transfers. Fence READY, chunk requests, and final acknowledgement using the current transfer's receive boundaries.
- Keep the combined quota page fixed by default. Coalesce automatic updates, ignore timestamp-only changes, and allow a manual refresh with F5.
- Set a separate PC status refresh interval and enforce the JPEG payload limit before opening an image transaction.
- Keep the previous candidate's per-user settings and Startup shortcut separate.

## v1.0.0 candidate

- Portable Windows x64 build with a bilingual setup wizard, tray, and per-user settings.
- Verified MiniToo static display protocol carried forward. Added guarded startup, sleep notification handling, and bounded reconnects for transport failures.
- Codex App Server and Antigravity CLI quota sources are independent of the pages that display them.
- Added selectable quota pages, PC status, date and time, and static user images.
- Included source, dependency notices, and a DEMO preview.
