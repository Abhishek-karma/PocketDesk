# PocketDesk

PocketDesk lets an Android phone control a Windows PC on the same local
network: touchpad, keyboard, screen view, media keys, presentation remote, and
phone-to-PC file upload. Internet access through the self-hostable relay is
**experimental** until the hosted two-network acceptance test passes.

**Current stage:** public beta preparation (version 0.1.0). The botched
milestone wording in older docs is replaced by this file. No open-source or
commercial licence has been selected yet; the project owner must choose one.

## Supported platforms

- **PC server:** Windows 10 and Windows 11 (x64), packaged as `PocketDesk.exe`.
  The portable EXE and installer are unsigned, so SmartScreen shows an
  "unknown publisher" warning. Linux development and test runs are supported
  for contributors only.
- **Phone client:** Android 7.0 or newer (API 24+) with the Flutter app, or a
  modern mobile browser on the same LAN. iOS is not supported or verified.

## What works in this beta

- LAN-first connection over one TLS port (default 8765) with certificate
  fingerprint pinning in the Flutter app and a manual fingerprint check in the
  browser.
- Pairing by QR code or manual address/port/code/fingerprint, with a one-time
  6-digit code that expires after 120 seconds.
- Touchpad with scroll rail, gestures, sensitivity, natural scrolling, and
  haptics; keyboard with Unicode text, sticky modifiers and shortcuts.
- Screen view with Control/View modes, drag, scroll, quick keys, precision
  loupe, quality presets, statistics, landscape fullscreen, wake lock,
  background pause and reconnect auto-resume.
- Media and presentation keys, opt-in lock/sleep actions, and file upload to
  `%USERPROFILE%\PocketDesk\Received\` with SHA-256 verification and quotas.
- Per-device keys, session grants, attended/unattended policy, audit log, tray
  device management, revoke and panic hotkey.
- Experimental internet relay: PC and phone connect outbound to a self-hosted
  rendezvous/relay. It forwards opaque end-to-end TLS bytes only. Do not expose
  it as a public service until hosting, signing keys, kill-switch ownership and
  the hosted two-network test are approved and recorded.

## Install

### Windows

Use the installer `PocketDesk-<version>-Setup.exe` from a GitHub Release or the
`dist/` build folder. It installs to `Program Files`, adds one private-network
firewall rule, and offers optional desktop and Start-with-Windows shortcuts.
Uninstall removes program files, shortcuts and the firewall rule, and keeps
your settings, paired devices, logs and received files in `%APPDATA%\PocketDesk`
and `%USERPROFILE%\PocketDesk\Received`.

For the portable `PocketDesk.exe`, allow the Windows Firewall prompt on
**Private networks** only. See [`docs/PACKAGING.md`](docs/PACKAGING.md).

### Android

Install the signed release APK from a GitHub Release when the owner has added
the release signing secrets. Debug APKs from CI are for testing only and are not
release builds. Release builds read the keystore from environment variables
(`POCKETDESK_KEYSTORE_PATH`, `POCKETDESK_KEYSTORE_PASSWORD`,
`POCKETDESK_KEY_ALIAS`, `POCKETDESK_KEY_PASSWORD`); the build fails instead of
falling back to debug signing.

The tag release workflow needs four GitHub Actions repository secrets:

- `POCKETDESK_KEYSTORE_BASE64`: Base64 text of the production `.jks` keystore.
- `POCKETDESK_KEYSTORE_PASSWORD`: keystore password.
- `POCKETDESK_KEY_ALIAS`: key alias inside the keystore.
- `POCKETDESK_KEY_PASSWORD`: password of that key alias.

Setup steps:

1. On a trusted PC, create a production keystore outside the repository:
   `keytool -genkeypair -v -keystore pocketdesk-release.jks -alias pocketdesk -keyalg RSA -keysize 2048 -validity 10000`.
   Back up the keystore and passwords in a password manager.
2. Encode the keystore as one Base64 line: run
   `[Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\secure\pocketdesk-release.jks"))`
   in PowerShell, or `base64 -w 0 pocketdesk-release.jks` on Linux/macOS.
3. In GitHub, open **Settings → Secrets and variables → Actions** and add the
   four secrets above under **Repository secrets**. Never put them in a file,
   issue or pull request.
4. Push a tag that matches both `server/pyproject.toml` and
   `mobile/pubspec.yaml` (for example `v0.1.0`). The workflow checks the tag,
   builds the signed APK, compares the APK certificate SHA-256 with the
   keystore, and publishes the release only when all jobs pass.
5. Check that the signing job passed and that the certificate SHA-256 in its
   step summary matches the production key.

See [`docs/PACKAGING.md`](docs/PACKAGING.md) for more detail.

### Build from source

```bash
# server
cd server
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pocketdesk

# mobile
cd mobile
flutter pub get
flutter run

# Windows packaging (from the repo root)
powershell -ExecutionPolicy Bypass -File packaging/build_windows.ps1

# checks
cd server && ruff check . && ruff format --check . && mypy src && pytest
cd mobile && flutter analyze && flutter test
```

## Pair and connect

1. Start PocketDesk on the PC. Right-click the tray icon and choose **Show
   pairing QR**.
2. Scan the QR with the Flutter app, or enter the address, port, 6-digit code
   and 64-character certificate fingerprint in the manual screen.
3. In a phone browser, open the QR URL, compare the certificate fingerprint
   with the browser certificate details, tick **I verified this fingerprint**,
   then pair.
4. Check the tray indicator and "Controlled by" status while a phone is
   connected.

The phone app pins the certificate fingerprint and rejects a changed server
identity. The browser cannot pin certificates; it is a secondary LAN client.

## Network and security limits

- The LAN server accepts private-network peers only and uses TLS. Both devices
  must be on the same non-guest Wi-Fi; guest networks and client isolation block
  pairing. Open the firewall rule for the Private profile only.
- Remote control of elevated windows, UAC prompts, the Windows lock screen,
sign-in screen and secure desktop is a required product feature. The
service/agent path detects the desktop state, requires LocalSystem access
in the active session to open and switch to the Winlogon desktop, reports the
state over authenticated IPC, and releases held input across a transition
without closing an authorized session. The Windows service launches the
LocalSystem agent in the active console session automatically, and the service
installer configures that account and the shared state ACL. Agent IPC uses an
ACL-restricted named pipe with a token-protected loopback fallback. Real Windows
10/11 verification is still open; without secure-desktop access those states
return `not_available`. Unattended access still requires
an active unlocked desktop, an explicit PC-side toggle, a 900-second idle limit
and a 7-day absolute limit, and never unlocks or bypasses Windows security.
- Uploaded files are never auto-opened. The executable extension blocklist is
  not antivirus scanning.
- The web client keeps its token in browser `localStorage`. Use the Flutter app
  for stronger identity pinning. Do not use the web client over the internet.
- Panic hotkey `Ctrl+Alt+Shift+P` disconnects all clients and pauses the server.
  Revoke lost devices from the tray. Logs contain no tokens, pairing codes or
  typed text.
- Internet relay is experimental. It needs a hosted deployment decision and a
  real two-network test before it is generally available.

## Updates and uninstallation

There is no auto-update. Download the newer installer and run it; upgrades keep
`%APPDATA%\PocketDesk` data, shortcuts and the single firewall rule. Uninstall
from Windows Settings; user data and received files stay. To reset pairing,
quit PocketDesk and delete `%APPDATA%\PocketDesk`.

## Troubleshooting

See [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) for the full guide: firewall
rules, same-Wi-Fi checks, fingerprint mismatch, expired codes, black or slow
screen view, blocked input into elevated windows, file upload failures,
reset/uninstall, and configuration. Quick checks:

- Phone cannot reach the PC: same non-guest Wi-Fi, VPN off for local traffic,
  firewall Private rule, test `https://<pc-ip>:8765/` from the phone.
- Fingerprint mismatch: the PC certificate changed (DHCP or reinstall); scan a
  new QR or clear the browser token.
- Screen view is slow: choose the Smooth preset or lower fps/quality/scale.

## Known limitations

- Windows-only server; macOS/Linux agents are not shipped. iOS is not verified.
- The EXE and installer are unsigned until a Windows code-signing certificate
  is purchased.
- Secure desktop, lock screen, sign-in and UAC support is implemented in the
service/agent path, with automatic LocalSystem agent launch, an ACL-restricted
named-pipe IPC transport and a token-protected loopback fallback. It is covered
by Linux unit tests with fakes, but real Windows 10/11 verification is still
open. Windows security is not weakened or bypassed to provide it.
- Internet relay has no hosted public deployment; physical-device QA, clean
  Windows 10/11 install/uninstall, the 8-hour unattended soak and threat-model
  sign-off are release gates and are not complete yet.
- No clipboard sync, audio streaming, PC-to-phone transfer, gamepad or
  resumable transfers.

## Security vulnerability reporting

Do not open a public issue with exploit details, tokens, pairing codes,
certificates or screenshots of private data. Report privately to the project
owner through GitHub's private vulnerability reporting for
`Abhishek-karma/PocketDesk` (or a private channel agreed with the owner). Include
the affected version/commit, platform, reproduction steps and impact. The
project has no bug-bounty program.

## Screenshots

| Touchpad | Keyboard | Screen view |
|---|---|---|
| ![Touchpad](docs/screenshots/touchpad.png) | ![Keyboard](docs/screenshots/keyboard.png) | ![Screen view](docs/screenshots/screen.png) |
| **Media** | **Files** | **Settings** |
| ![Media](docs/screenshots/media.png) | ![Files](docs/screenshots/files.png) | ![Settings](docs/screenshots/settings.png) |

## Documentation index

| File | Purpose |
|---|---|
| `AGENTS.md` | Rules for the coding agent |
| `docs/ARCHITECTURE.md` | Components, stack, folders, configuration |
| `docs/ARCHITECTURE-REMOTE.md` | Next-phase modular and internet architecture |
| `docs/AUDIT.md` | Repository audit, weaknesses, open questions |
| `docs/PROTOCOL.md` | Wire protocol v1 (LAN source of truth) |
| `docs/PROTOCOL-V2.md` | v2 device keys, sessions, permissions, relay |
| `docs/SECURITY.md` | Mandatory v1 security requirements |
| `docs/THREAT-MODEL.md` | Threats, mitigations, R11 review checklist and sign-off record |
| `docs/FEATURES.md` | Feature specs and acceptance criteria |
| `docs/ROADMAP.md` | v1 milestones and M8 checklist |
| `docs/ROADMAP-REMOTE.md` | Next-phase roadmap (R0–R11) |
| `docs/M8-PLAN.md` | Milestone 8 design input |
| `docs/TESTING.md` | Test strategy, automated jobs and manual checklists |
| `docs/QA-BUG-TRACKER.md` | Bug log and physical-device acceptance procedures |
| `docs/PACKAGING.md` | Windows EXE/installer build and release signing |
| `docs/USER_GUIDE.md` | Install, pair, controls, troubleshooting |
| `docs/PERF.md` | Measured latency/CPU and soak results |
| `mobile/README.md` | Flutter app setup, pairing and permissions |
