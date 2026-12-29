# Release Checklist & Physical-Device Test Matrix

Use this checklist before tagging any release. Automated CI results do **not**
substitute for physical Windows 10/11 and Android verification.

## 1. Automated release gates (CI)
- [ ] `server` job green (`ruff check .`, `ruff format --check .`, `mypy src`, `pytest`, `pip-audit`)
- [ ] `server-windows` job green (`pytest -q` on `windows-latest`)
- [ ] `windows-package` job green (PyInstaller `PocketDesk.exe` + Inno Setup installer + `SHA256SUMS.txt`)
- [ ] `mobile` job green (`flutter analyze`, `flutter test`, debug APK build)
- [ ] `android-release-verify` job green (release APK build + signature check)
- [ ] Tag matches `server/pyproject.toml`, `server/src/pocketdesk/__init__.py`, `mobile/pubspec.yaml`, `packaging/version_info.txt`, and `packaging/pocketdesk.iss`
- [ ] `docs/RELEASE-NOTES-<version>.md` exists and lists verified vs unverified items honestly

## 2. Security & packaging gates
- [ ] No hardcoded secrets, tokens, keys, pairing codes, typed text, or clipboard contents in code or logs
- [ ] `PocketDeskHelper` not installed from a user-writable directory when used in production (requires `Program Files` / Admin-protected path)
- [ ] Installer upgrade tested over previous release (keeps `%APPDATA%\PocketDesk` and `Received\`, keeps single Private firewall rule)
- [ ] Uninstall removes program files, shortcuts, firewall rule, and stops/deletes `PocketDeskHelper` + `%ProgramData%\PocketDesk-Helper` cleanly
- [ ] Checksum verification (`SHA256SUMS.txt`) passes for every release asset
- [ ] Known limitation documented: Windows EXE/installer are currently unsigned (SmartScreen warning) until Authenticode signing is configured

## 3. Physical-device test matrix

Mark each cell `PASS` / `FAIL` / `UNVERIFIED` with device model, OS build, and commit SHA.

| # | Scenario | Windows 10 | Windows 11 | Android | Notes / Expected |
|---|---|---|---|---|---|
| 1 | Clean install & first launch (with WebView2) | UNVERIFIED | UNVERIFIED | UNVERIFIED | Window opens ~920×640, tray icon appears, single Private firewall rule |
| 2 | Launch without WebView2 Runtime | UNVERIFIED | UNVERIFIED | N/A | Clear message shown, server keeps running in tray |
| 3 | QR pairing & v2 `hello_v2` handshake | UNVERIFIED | UNVERIFIED | UNVERIFIED | Pairs in <3 s, no bearer token stored on phone |
| 4 | Manual code pairing + wrong/expired code | UNVERIFIED | UNVERIFIED | UNVERIFIED | Plain-language errors, 5 wrong codes burn code, lockout enforced |
| 5 | Certificate mismatch & identity key change | UNVERIFIED | UNVERIFIED | UNVERIFIED | Rejected before sending `hello_v2`, status shows error (not stuck) |
| 6 | Touchpad, scroll rail, Scroll toggle, quick actions | UNVERIFIED | UNVERIFIED | UNVERIFIED | Low latency, no stuck button on lift/background/disconnect |
| 7 | Keyboard Unicode (`Hello ñ 😀 日本語`), sticky mods, custom shortcuts | UNVERIFIED | UNVERIFIED | UNVERIFIED | Cursor stays visible after typing; `Ctrl+Alt+Del` rejected |
| 8 | 3-step gesture guide first-run, Skip, reopen from Settings | N/A | N/A | UNVERIFIED | Appears once, skippable, reopens cleanly |
| 9 | Screen view (Control/View, drag, loupe, presets, rotate, multi-monitor) | UNVERIFIED | UNVERIFIED | UNVERIFIED | Taps accurate within 5 px, pauses on background, resumes on reconnect |
| 10 | Media, volume, Slides (`Presenting`), opt-in Lock/Sleep | UNVERIFIED | UNVERIFIED | UNVERIFIED | Disabled when disconnected; Sleep/Lock only when enabled |
| 11 | File upload (picker auto-start, Share target, 500 MB SHA-256, blocked `.exe`/`.vbs`) | UNVERIFIED | UNVERIFIED | UNVERIFIED | Exact SHA-256 match, temp cache cleared, reconnect handles picker return |
| 12 | Clipboard **Paste on PC** / **Copy from PC** | UNVERIFIED | UNVERIFIED | UNVERIFIED | `Ctrl+V` only after `clipboard_ok`; Unicode intact; no logging |
| 13 | Clipboard auto-sync (opt-in, foreground-only, echo loop, sensitive skip) | UNVERIFIED | UNVERIFIED | UNVERIFIED | Skips KeePass/Bitwarden/1Password & `EXTRA_IS_SENSITIVE`; stops on background |
| 14 | Network interruption (Wi-Fi off 10 s / roaming / Doze) | UNVERIFIED | UNVERIFIED | UNVERIFIED | Detects half-open socket via pong timeout; auto-reconnects without re-pair |
| 15 | Revoke device while active & on lock screen | UNVERIFIED | UNVERIFIED | UNVERIFIED | Closes immediately (`4401`), releases held input, next connect rejected |
| 16 | Panic hotkey (`Ctrl+Alt+Shift+P`) | UNVERIFIED | UNVERIFIED | UNVERIFIED | Disconnects all, releases held input, rejects pairing until Resume |
| 17 | Lock screen & UAC prompt control (`PocketDeskHelper` installed) | UNVERIFIED | UNVERIFIED* | UNVERIFIED | *Proof capture succeeded on Win11 `b4100bc`; full end-to-end matrix still open |
| 18 | Reboot before sign-in (unattended pre-sign-in) | N/A (not impl) | N/A (not impl) | N/A | Requires `PocketDeskNet` service + `%ProgramData%` migration |
| 19 | Fast User Switching / multiple Windows sessions | UNVERIFIED | UNVERIFIED | UNVERIFIED | Pipe DACL must update to new console user; no stale session access |
| 20 | Accessibility (`360 dp`, landscape, `200%` font, TalkBack, dark/light) | UNVERIFIED | UNVERIFIED | UNVERIFIED | No clipping/overflow, clear focus rings, contrast ≥ 4.5:1 |
| 21 | Long-duration stability (30 min screen stream + 4 hr idle) | UNVERIFIED | UNVERIFIED | UNVERIFIED | No memory/handle leak, no unexpected disconnects |
| 22 | Upgrade & clean uninstall (including `PocketDeskHelper` removal) | UNVERIFIED | UNVERIFIED | N/A | Service deleted, `%ProgramData%\PocketDesk-Helper` removed, firewall cleaned |
