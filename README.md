# PocketDesk

PocketDesk lets an Android phone control a Windows PC on the same local
network: touchpad, keyboard, screen view, media and presentation keys, and
phone-to-PC file upload. It is a **LAN-only** remote for your own PC — no
internet relay, no unattended access and no cloud account.

The app pairs once (QR or manual code) and reconnects automatically. The PC
shows connected devices and can disconnect or revoke them; a panic hotkey stops
everything.

**Current stage:** v1 (LAN-only). The full requirements and testable
acceptance criteria are in [`docs/REQUIREMENTS.md`](docs/REQUIREMENTS.md). No
open-source or commercial licence has been selected yet; the project owner must
choose one.

## Supported platforms

- **PC server:** Windows 10 and Windows 11 (x64), packaged as `PocketDesk.exe`
  and a normal-user tray app (no Windows service, no LocalSystem agent). The
  portable EXE and installer are unsigned, so SmartScreen shows an "unknown
  publisher" warning. Linux development and test runs are supported for
  contributors only.
- **Phone client:** Android 7.0 or newer (API 24+) with the Flutter app. iOS is
  not supported. The browser client was removed; the app is the only client.

## What works in v1

- LAN connection over one TLS port (default 8765) with certificate and server
  identity fingerprint pinning in the Flutter app.
- Pairing by QR code or manual address/port/code/fingerprint, with a one-time
  6-digit code that expires after 120 seconds; reconnects automatically without
  re-pairing.
- Touchpad with scroll rail, gestures, sensitivity, natural scrolling, and
  haptics; keyboard with Unicode text, sticky modifiers and shortcuts.
- Screen view with Control/View modes, drag, scroll, quick keys, precision
  loupe, quality presets, statistics, landscape fullscreen, wake lock,
  background pause and reconnect auto-resume.
- Media and presentation keys, opt-in lock/sleep actions, and file upload to
  `%USERPROFILE%\PocketDesk\Received\` with SHA-256 verification, quotas and a
  blocked executable extension list.
- Per-device records (device keys), least-privilege permissions, audit log,
  tray device list with Disconnect/Revoke, Revoke all and the panic hotkey.

## Not in v1

Internet relay, unattended access, UAC/lock-screen/sign-in-screen control,
clipboard sync, audio streaming, iOS, browser client, gamepad emulation and
PC-to-phone file transfer.

## Install

### Windows

Use the installer `PocketDesk-<version>-Setup.exe` from a GitHub Release or the
`dist/` build folder. It installs to `Program Files` as a normal-user tray app,
adds one private-network firewall rule, and offers optional desktop and
Start-with-Windows shortcuts. Uninstall removes program files, shortcuts and
the firewall rule, and keeps your settings, paired devices, logs and received
files in `%APPDATA%\PocketDesk` and `%USERPROFILE%\PocketDesk\Received`.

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
   pairing QR** (or **Show pairing code** for manual entry).
2. Scan the QR with the Flutter app, or enter the address, port, 6-digit code
   and 64-character certificate fingerprint in the manual screen.
3. Check the tray indicator and "Controlled by" status while a phone is
   connected; use the tray **Devices** menu to Disconnect or Revoke.

The app pins the certificate fingerprint and the server identity key and
rejects a changed server identity.

## Network and security limits

- The server accepts private-network peers only and uses TLS on one port. Both
  devices must be on the same non-guest Wi-Fi; guest networks and client
  isolation block pairing. Open the firewall rule for the Private profile only.
- The server runs as the logged-in user in the tray (no Windows service and no
  LocalSystem agent). UAC prompts, the lock screen and the sign-in screen are
  not controlled; the server never weakens or bypasses Windows security.
- Uploaded files are never auto-opened. The executable extension blocklist is
  not antivirus scanning.
- Panic hotkey `Ctrl+Alt+Shift+P` disconnects all clients and pauses the server.
  Revoke lost devices from the tray. Logs contain no tokens, pairing codes or
  typed text.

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
  new QR.
- Screen view is slow: choose the Smooth preset or lower fps/quality/scale.

## Known limitations

- Windows-only server; macOS/Linux agents are not shipped. iOS is not supported.
- The EXE and installer are unsigned until a Windows code-signing certificate
  is purchased.
- UAC prompts, the lock screen and the sign-in screen are not controlled.
- Internet relay and unattended access are not part of v1.
- No clipboard sync, audio streaming, gamepad or PC-to-phone transfer.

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
| `docs/REQUIREMENTS.md` | v1 LAN requirements and testable acceptance criteria |
| `docs/ARCHITECTURE.md` | Components, stack, folders, configuration |
| `docs/PROTOCOL.md` | Wire protocol v1 (LAN source of truth) |
| `docs/PROTOCOL-V2.md` | LAN device keys, sessions and permissions |
| `docs/SECURITY.md` | Mandatory v1 security requirements |
| `docs/THREAT-MODEL.md` | LAN threats and mitigations |
| `docs/FEATURES.md` | Feature specs and acceptance criteria |
| `docs/ROADMAP.md` | v1 milestones and M8 checklist |
| `docs/ROADMAP-v1.1.md` | v1.1+ upcoming features roadmap |
| `docs/M8-PLAN.md` | Milestone 8 design input |
| `docs/TESTING.md` | Test strategy, automated jobs and manual checklists |
| `docs/QA-BUG-TRACKER.md` | Bug log and physical-device acceptance procedures |
| `docs/PACKAGING.md` | Windows EXE/installer build and release signing |
| `docs/USER_GUIDE.md` | Install, pair, controls, troubleshooting |
| `docs/PERF.md` | Measured latency/CPU and soak results |
| `mobile/README.md` | Flutter app setup, pairing and permissions |

The internet-relay, unattended-access, service/agent and browser-client work
is preserved on the `archive/remote-features` branch.
