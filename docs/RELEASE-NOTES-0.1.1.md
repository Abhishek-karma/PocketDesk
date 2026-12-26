# PocketDesk v0.1.1 — v1.1 features and UI redesign

PocketDesk v0.1.1 keeps the LAN-only security model while adding manual
one-tap clipboard text, custom keyboard shortcuts, Android share-to-upload, and
a redesigned UI across both the Android app and Windows desktop window.

## Highlights

- **Manual clipboard text (opt-in permission `clipboard.text`):** one-tap send
  and fetch of Unicode text from the phone's `Keys` bottom panel. Never synced
  automatically and never logged. Pre-v0.1.1 paired devices must enable
  `clipboard.text` (or re-pair) before using it.
- **Custom keyboard shortcuts:** save and trigger custom hotkey combinations
  locally on the phone with **Add shortcut**.
- **Android share target:** share files from other apps directly into
  **Files**, queued for explicit upload (never auto-uploaded), with cleanup on
  dismiss.
- **Redesigned Android app:** four tabs (**Control**, **Screen**, **Media**,
  **Files**), flat light/dark themes, `#2563EB` / `#8AB4F8` accent, `28/18/16/14`
  type scale, large `56 dp` remote controls and `48 dp` standard targets,
  one-handed **Media** layout (`Play / Pause`, direct volume buttons, slide
  controls), single **Send files** primary action, and **Connect** with **Scan
  QR code** (primary) and **Enter code** (secondary).
- **Redesigned Windows desktop window (`pywebview`/WebView2):** replaces the
  raw ctypes status window with a resizable ~920×640 local HTML/CSS/JS window
  alongside the `pystray` tray icon — **Home** (status, large QR, manual code,
  connected phone, **Disconnect**), **Devices** (permissions, **Revoke phone** /
  **Revoke all**), and **Settings** (existing settings + live **Allow system
  actions** toggle), light/dark mode following Windows, keyboard navigation, and
  an always-visible **Stop all** button while connected. No CDN, remote content,
  or extra network port. If Microsoft Edge WebView2 Runtime is missing,
  PocketDesk shows a clear notice and keeps running in the system tray.
- **Bug fix:** closing or exiting the background server on Windows now reliably
  stops the WebView2 window instead of hanging.

## Requirements and verification

- Automated checks on the release commit: server `ruff check`,
  `ruff format --check`, `mypy src`, `pytest` (Linux and Windows), `pip-audit`;
  mobile `flutter analyze`, `flutter test` (including `360 dp` @ `200%` font
  scale and `800×360` landscape layout tests); Windows PyInstaller EXE +
  installer build; signed Android release APK verification.
- Physical Android phone and real Windows 10/11 WebView2 checks (camera QR,
  TalkBack, live dark/light switching, share target, Unicode clipboard,
  missing-WebView2 fallback) remain manual and are not marked verified by CI.

## Install

- **Windows:** run `PocketDesk-0.1.1-Setup.exe` (installs per-machine, adds one
  Private-profile firewall rule for TCP 8765). Portable `PocketDesk.exe` is
  also attached. Requires Microsoft Edge WebView2 Runtime for the desktop
  window (preinstalled on most Windows 10/11 PCs). Binaries are unsigned, so
  SmartScreen may warn.
- **Android:** install `PocketDesk-0.1.1.apk` (signed release build). Android
  7.0+ is required.

## Not in v0.1.1

Internet relay, unattended access, UAC/lock-screen/sign-in-screen control,
automatic background clipboard sync, audio streaming, iOS, browser client,
gamepad emulation, and PC-to-phone file transfer.
