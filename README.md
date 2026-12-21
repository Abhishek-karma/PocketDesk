# PocketDesk

Control your PC from your phone over Wi‑Fi: touchpad, keyboard, screen view, media keys, presentation remote, and file transfer.

## Goals
- Low latency (<50 ms input on LAN)
- Simple pairing (scan a QR code)
- Secure by default (LAN only, token auth, TLS with fingerprint verification)
- Windows first; macOS/Linux later

## Non-goals (v1)
- Internet/NAT-traversal remote access (use a VPN like Tailscale if needed)
- Audio streaming, monitor-spanning/auto-switching layouts, remote file browser editing
- Copying any proprietary app's branding or assets

## How it works
```
Phone (Flutter app / web client)  <== WSS over LAN (one TLS port) ==>  PC server (Python/aiohttp)
  touch, keys, media actions                                           injects OS input
  shows screen frames   <---------- 0x01 JPEG frames ----------------  captures screen
  uploads files         ----------- 0x02 chunks --------------------->  saves to ~/PocketDesk/Received/
```
One TLS port (default **8765**) serves the web client, the pairing endpoint, and the WebSocket. The QR contains a one-time code and the certificate fingerprint. The Flutter app pins that fingerprint automatically; the browser client requires a one-time manual fingerprint check before storing the token.

## Quick start (after Milestone 2)
1. `python -m pocketdesk` on the PC — a QR code and 6-digit code appear in the tray/console.
2. On the same Wi‑Fi, scan the QR:
   - Flutter app: verifies the pinned fingerprint, pairs, and remembers the PC.
   - Phone browser: opens the landing page, compare the shown fingerprint with the browser certificate details, tick "I verified this fingerprint", then pair.
3. Use the touchpad. The tray shows "Controlled by <device>" while connected.
4. Panic: press `Ctrl+Alt+Shift+P` on the PC to disconnect all clients and pause the server.

## Mobile app (Milestone 6)
```bash
cd mobile
flutter pub get
flutter run
```
Scan the PC QR to pin the certificate and pair. The manual fallback, mDNS
discovery, permissions and test commands are documented in
[`mobile/README.md`](mobile/README.md).

## Screenshots

| Touchpad | Keyboard | Screen view |
|---|---|---|
| ![Touchpad](docs/screenshots/touchpad.png) | ![Keyboard](docs/screenshots/keyboard.png) | ![Screen view](docs/screenshots/screen.png) |
| **Media** | **Files** | **Settings** |
| ![Media](docs/screenshots/media.png) | ![Files](docs/screenshots/files.png) | ![Settings](docs/screenshots/settings.png) |

## Windows server executable (Milestone 7)
Build the portable EXE and installer:

```powershell
cd server
.venv\Scripts\python.exe -m pip install -e ".[dev,packaging]"
cd ..
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

Artifacts are written to `dist/`:

- `PocketDesk.exe` — portable, no Python required.
- `PocketDesk-<version>-Setup.exe` — per-machine installer with a private-network
  firewall rule and optional Start-with-Windows task (built when Inno Setup 6 is
  installed).

The binaries are unsigned until a code-signing certificate is added, so Windows
SmartScreen shows an "unknown publisher" warning. Packaging details, data paths
and the clean-machine checklist are in
[`docs/PACKAGING.md`](docs/PACKAGING.md). Install, pairing, controls and
troubleshooting are covered by the
[`user guide`](docs/USER_GUIDE.md).

## Repo layout
See `docs/ARCHITECTURE.md`. Documentation lives in `docs/`.

## Documentation index
| File | Purpose |
|---|---|
| `AGENTS.md` | Rules for the coding agent |
| `docs/ARCHITECTURE.md` | Components, stack, folders, configuration |
| `docs/ARCHITECTURE-REMOTE.md` | Next-phase design: modular architecture, internet transport, attended/unattended access, migration, acceptance criteria |
| `docs/AUDIT.md` | Repository audit: reusable parts, weaknesses, risks and open questions |
| `docs/PROTOCOL.md` | Wire protocol v1 — **source of truth** for LAN |
| `docs/PROTOCOL-V2.md` | Draft v2 protocol: device keys, sessions, permissions, relay |
| `docs/SECURITY.md` | v1 mandatory security requirements |
| `docs/THREAT-MODEL.md` | Threats and mandatory tests for internet, relay and unattended access |
| `docs/FEATURES.md` | Feature specs + acceptance criteria |
| `docs/ROADMAP.md` | v1 milestones and task checklist |
| `docs/ROADMAP-REMOTE.md` | Next-phase phased roadmap (R0–R11) |
| `docs/adr/` | Architecture decision records for the next phase (0001–0008) |
| `docs/TESTING.md` | Test strategy and manual checklist |
| `docs/QA-BUG-TRACKER.md` | QA bug log, severity/status rules and M8 QA checklist |
| `docs/M8-PLAN.md` | Milestone 8 design input (F8–F10 precision control) |
| `docs/PACKAGING.md` | Windows EXE/installer build, data paths and release checks |
| `docs/USER_GUIDE.md` | Install, pair, controls and troubleshooting |
| `docs/PERF.md` | Measured latency/CPU for the packaged server |
| `mobile/README.md` | Flutter app setup, pairing and permissions |
