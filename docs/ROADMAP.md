# Roadmap & Task Checklist

> **Current status (`v0.1.2`, commit `499860c`):** M0–M7, the v1.1 UX/UI
> redesign, and the opt-in `PocketDeskHelper` code are merged on `main`. See
> [`REQUIREMENTS.md`](REQUIREMENTS.md) for the verified per-feature status
> matrix, [`RELEASE-CHECKLIST.md`](RELEASE-CHECKLIST.md) for physical-device
> gates, and [`adr/0010-audit-remediation-and-architecture.md`](adr/0010-audit-remediation-and-architecture.md)
> for the next milestone (`PocketDeskNet` pre-sign-in service split, E2E relay,
> and installer bundling).
>
> The historical v1 scope below was LAN-only. Long-term requirements (internet
> relay, unattended access, pre-sign-in lock/sign-in/UAC control) remain
> intentional product goals; only the browser client, audio, iOS, and gamepad
> emulation remain out of scope.
>
> M2–M5 and M8 originally shipped a browser client; its items below are kept
> as historical record only — the Android app is the only client.

Work top to bottom. Tick a box **in the same commit** as the work. Do not start a milestone until the previous one's **Done when** passes. Docs (`PROTOCOL.md`, `SECURITY.md`) are updated before code when behaviour changes.

## Milestone 0 — Project setup
- [x] Create repo structure from `ARCHITECTURE.md` (including `docs/`, `.github/workflows/`)
- [x] `server/pyproject.toml` with pinned deps + dev tools (ruff, mypy, pytest, pytest-asyncio, pip-audit)
- [x] CI workflow: `ruff check`, `mypy`, `pytest`, `pip-audit`
- [x] `config.py` with user config dir, single port 8765, full settings table, logging setup
**Done when:** `pytest`, `ruff check .` and `mypy src` run green on the skeleton; CI is green.

## Milestone 1 — Secure connection core
- [x] Pydantic models for every message in `protocol/messages.py` + binary codec in `codec.py` (per `PROTOCOL.md`)
- [x] TLS cert generation + fingerprint + regeneration on IP change (`auth/tls.py`)
- [x] Pairing: one-time code, `/pair`, token hashing/storage, lockout, web landing page skeleton
- [x] Single-port `aiohttp` HTTPS + WSS server: hello/auth gate, ping/pong RTT, timeouts, 64 KiB frame cap, private-IP check, close codes
- [x] QR generation (console ASCII + PNG image; the tray window lands in M4) with full fingerprint
- [x] Injector interfaces + fakes (`input/base.py`)
- [x] Security tests **1–4, 7, 8, 13, 17 (backend), 18 (token/code)** from `SECURITY.md` §12
**Done when:** a Python test client can pair, connect, ping, and is rejected in every tagged M1 failure case; logs contain no token or code.

## Milestone 2 — Mouse & keyboard
- [x] `input/mouse.py`, `input/keyboard.py` with allowlist + Unicode injection
- [x] Move coalescing (~8 ms), per-bucket rate limiting
- [x] Minimal web client (`server/web/`): touchpad area, buttons, text box, special-key bar, RTT indicator
- [x] Web client pairing/verification flow and token storage
- [x] Security tests **6, 15 (pointer/text/hotkey), 18 (typed text)** from `SECURITY.md` §12
**Done when:** from a phone browser you can verify the fingerprint, pair, move the cursor, click, scroll, and type Unicode text. (F1–F3)

## Milestone 3 — Screen view
- [x] `screen/capture.py` (mss) + `streamer.py` with fps/quality/scale and adaptive quality
- [x] `0x01` frame codec + `screen_info`, `screen_ack`, `tap_abs`, monitor selection
- [x] Web client canvas/img rendering + tap-to-click, long-press, pinch-to-zoom view
- [x] Security test **15 (screen bucket)** from `SECURITY.md` §12
**Done when:** F4 acceptance passes in the web client.

## Milestone 4 — Media, presentation, system, tray UI
- [x] `input/media.py`, presentation action mapping, opt-in system actions
- [x] Tray icon (status colours), device list with disconnect/revoke, "Revoke all", settings, pause/resume, panic hotkey
- [x] Connection notifications and "Controlled by" indicator
- [x] Web client media/presentation/system buttons and status indicator
- [x] Security tests **12, 16, 17 (UI)** from `SECURITY.md` §12
**Done when:** F5 and F7 pass in the web client; `SECURITY.md` §5 (device trust/indicators) and §9 (panic) implemented and tested.

## Milestone 5 — File transfer
- [x] `files/transfer.py` with sanitizer, SHA‑256, size limit, collision handling, executable rejection
- [x] Web client file-picker upload UI with `file_progress`
- [x] Security tests **5, 9, 10, 11** from `SECURITY.md` §12
**Done when:** F6 passes in the web client; `SECURITY.md` §8 (file safety) implemented and tested, including hostile filename and checksum cases.

## Milestone 6 — Flutter app
- [x] Flutter project, Riverpod, `flutter_secure_storage`
- [x] `core/` protocol client: certificate pinning, reconnect/backoff, ping/RTT, binary frames
- [x] QR scanner, mDNS discovery, pairing + manual-pin fallback documented
- [x] Features: touchpad, keyboard, screen, media/presentation, file upload
- [x] Settings screen (sensitivity, scroll, natural scrolling, haptics, theme), connection status + latency
- [x] Security test **14** from `SECURITY.md` §12
**Done when:** every feature in `FEATURES.md` works from the native app on a real Android device.
**Status:** `flutter analyze`, `flutter test`, Android debug APK build, and live core pairing/pinning/screen/file-upload smoke pass; physical-device acceptance remains a manual check.

## Milestone 7 — Packaging & polish
- [x] PyInstaller build; Windows installer (Inno Setup or MSIX); optional start-with-Windows
- [x] Windows Firewall rule prompt/helper
- [x] README screenshots, user guide, troubleshooting (firewall, same Wi-Fi, fingerprint check, DHCP re-pair)
- [x] Performance pass: record idle/streaming/file-transfer latency and CPU in `docs/PERF.md`
**Done when:** a clean Windows machine can install, pair, and use all features without a dev environment.
**Status:** all implementation items are complete. Packaged smoke, an emulator app run (pairing, touchpad, keyboard, screen, media, file upload), and an installer install→reinstall→uninstall pass on the dev PC (files, shortcuts, one private firewall rule, installed-EXE smoke, data preserved on uninstall) are verified; `USER_GUIDE.md`, screenshots and `PERF.md` are in place. A truly clean Windows machine and physical-device camera/QR checks remain manual release gates.

## Milestone 8 — Precision control & screen view 2.0 (in progress)
Plan and design notes: [`M8-PLAN.md`](M8-PLAN.md). Protocol changes are additive, `v = 1`.
- [x] Protocol first: add `pointer_abs` (`down|move|up`), allow `tap_abs.b = middle`, define release-on-stop; update `PROTOCOL.md` §4.1/§8 and tests
- [x] Server: map `pointer_abs` into the streamed monitor rect with strict validation; release the button on `up`, `screen_stop`, monitor change and disconnect; tests
- [x] Server: composite the Windows cursor into frames, skip unchanged frames and drop to 2 fps when idle; JPEG downscale/subsampling pass; update `PERF.md` (real Windows static-desktop numbers recorded 2026-12-25)
- [x] Flutter: scroll rail on the touchpad's right edge with momentum, haptics, semantics and settings; pure controller + tests
- [x] Web: scroll rail parity
- [x] Flutter: screen Control/View modes, drag, two-finger scroll, precision loupe, control toolbar and quick keys
- [x] Web: screen drag/scroll/precision parity
- [x] Flutter: fullscreen landscape, wake lock, background pause, reconnect auto-resume and stats overlay
- [x] Web: fullscreen/wake lock/stats parity
- [x] Settings: rail speed/inertia/visibility, screen presets/custom values, precision loupe and stats; persist per device
- [ ] Docs: `FEATURES.md` F8–F10, `USER_GUIDE.md`, screenshots; physical-device and multi-monitor QA with findings logged in `QA-BUG-TRACKER.md` (docs updated; screenshots and physical QA remain)
**Done when:** F8–F10 pass on a real phone over 5 GHz Wi-Fi, a 30-minute stream soak is clean, and `pytest`, `ruff check .`, `mypy src`, `flutter analyze` and `flutter test` are green.
**Status (2026-12-25):** M8 implementation and automated checks are green: `flutter analyze`, `flutter test` (35 passed), server `ruff`/`mypy`, `npm`/Node JS syntax for all web files, headless-Chrome web smoke (`server/tools/web_smoke.py`, 16 checks), packaged EXE smoke (including native status window + Quit) and real Windows idle/static-desktop performance (4.5–4.7% of one core, zero idle encodes; see `PERF.md`). Release QA on 2026-12-25 fixed web screen-view crash/zoom/fling/lifecycle bugs, windowed-EXE startup crash on cp1252 console QR output, LAN QR-to-v2 pairing, and Windows test portability; findings are logged in `QA-BUG-TRACKER.md` (QA-006–QA-011). M8 is **not complete**: physical-phone QA, multi-monitor QA, 30-minute phone soak and clean Windows 10/11 install remain open (a connected Android device dropped off ADB before the live phone pass could finish). `FEATURES.md` F8–F10 acceptance on a physical phone is not verified.

**Stretch (not required for Done when):** three-finger tap = middle click and three-finger swipe = Task View/Show desktop · picture-in-picture screen preview on the touchpad · WebP frame type `0x03` with JPEG fallback.

## Backlog (post v1)
Out of v1 scope: internet connectivity, unattended access, clipboard sync,
audio streaming, PC→phone file transfer, video codecs, multi-monitor UI.
macOS, Linux, iOS, biometric app lock and localization are not in the active
roadmap (frozen scope); existing working code is preserved.
