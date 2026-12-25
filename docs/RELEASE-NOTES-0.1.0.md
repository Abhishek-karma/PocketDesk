# PocketDesk v0.1.0 — LAN-only phone remote

PocketDesk v0.1.0 is the first stable LAN-only release: one Android (Flutter)
app and one Windows server running as a normal-user tray app on the same
private network. Internet relay, unattended access, service/agent IPC, secure
desktop and the browser client are not part of v1.

## Highlights

- **Pair once, reconnect automatically:** QR scan or manual address/port/code/
  certificate fingerprint; v2 device-key pairing with v1 fallback; 6-digit
  one-time codes (120 s TTL), lockout and rate limits; TLS with certificate and
  server-identity pinning.
- **Touchpad and keyboard:** gestures, scroll rail, sensitivity/natural
  scrolling/haptics; Unicode text, special keys, sticky modifiers and
  shortcuts.
- **Screen view and control:** JPEG streaming, Control/View modes, drag,
  two-finger scroll/tap, precision loupe, quality presets (Smooth/Balanced/
  Sharp/Custom), multi-monitor selection, fullscreen/wake lock, background
  pause and reconnect auto-resume.
- **Media and presentation keys:** play/pause, next/prev, volume, mute;
  presentation next/prev/start/end/blank; opt-in lock/sleep actions.
- **Phone → PC file upload:** SHA-256 verified, saved to
  `%USERPROFILE%\PocketDesk\Received\` with sanitizer, quotas and blocked
  executable/script extensions (`.exe .bat .cmd .ps1 .msi .scr .vbs .js .hta
  .lnk .jar .reg .com`).
- **PC control:** tray/GUI device list with Disconnect, Revoke and Revoke all;
  per-device permissions; panic hotkey `Ctrl+Alt+Shift+P` disconnects all
  clients, releases held input and pauses the server until tray Resume.
- **Security:** TLS-only single port 8765, private-network-only source
  filtering, auth gate (5 s), rate limits, audit log without secrets, and no
  outbound calls.

## Requirements and verification

- Requirements and testable acceptance criteria: `docs/REQUIREMENTS.md`.
- Automated checks on the release commit: server `ruff`, `ruff format --check`,
  `mypy src` and `pytest`; mobile `flutter analyze` and `flutter test`.
- Physical Android phone and clean Windows 10/11 manual checks remain manual
  and are listed in `docs/TESTING.md` and `docs/QA-BUG-TRACKER.md`; they are
  not marked verified by automated runs.

## Install

- **Windows:** run `PocketDesk-0.1.0-Setup.exe` (installs per-machine, adds one
  Private-profile firewall rule for TCP 8765). The portable `PocketDesk.exe`
  is also attached. The binaries are unsigned, so SmartScreen may warn.
- **Android:** install `PocketDesk-0.1.0.apk` (signed release build). Android
  7.0+ is required.

## Not in v0.1.0

Internet relay, unattended access, UAC/lock-screen/sign-in-screen control,
clipboard sync, audio streaming, iOS, browser client, gamepad emulation and
PC-to-phone file transfer.
