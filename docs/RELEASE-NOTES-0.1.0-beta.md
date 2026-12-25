# PocketDesk 0.1.0 beta

First public beta of PocketDesk. Control a Windows PC from an Android phone on
the same local network. The internet relay is included as an experiment.

This release covers the changes since Milestone 7 (Windows packaging). The
package version is `0.1.0`.

## Highlights

### Precision control and screen view 2.0

- **Touchpad scroll rail** on the right edge, with momentum, haptics and
  settings for speed, inertia and visibility. Flutter app and web client.
- **Screen view 2.0:** Control and View modes, drag, two-finger scroll,
  quick-key toolbar, precision loupe, quality presets with custom values,
  statistics overlay, landscape fullscreen, wake lock, background pause and
  reconnect auto-resume. Flutter app and web client.
- **Per-device settings** for the scroll rail, screen presets, loupe and
  statistics.
- **Server:** additive v1 protocol commands `pointer_abs` and middle-button
  `tap_abs`, strict coordinate validation, button release on stop, monitor
  change and disconnect, cursor drawn into frames, idle frame skipping and a
  2 fps idle cap.

### Secure remote access

- **Device keys and v2 handshake** (`challenge` / `hello_v2`) with a stable
  server identity key, signature check, replay and expiry rejection, and no
  silent fallback to v1.
- **Session approval:** 6-digit one-time codes for internet pairing, pending
  session approval, layered rate limits with lockout, and a 900 s passive
  viewer timeout.
- **Unattended access policy:** off by default, requires an active unlocked
  desktop, 900 s idle limit and 7-day absolute limit. Both limits cannot be
  turned off. Turning unattended access off closes live sessions.
- **PC device management:** tray **Show pairing code** and **Devices** submenu
  with trust state, per-device permissions, unattended toggle with
  confirmation, last-seen time, disconnect and revoke. Revoke closes live
  sessions within 2 s.
- **Local audit log** for pairing, approval, permission changes, revoke,
  session start/end and saved files. It stores no codes, tokens or typed text.
- **Flutter approval screen** and readable permission-denied messages.

### Windows service and secure desktop (needs real Windows testing)

- Background **service** plus interactive **agent** split. The agent captures
  the screen and injects input. The service owns settings, device records,
  policy and listeners.
- **Desktop state detection** (`active`, `locked`, `sign_in`, `secure`,
  `none`). In states without an active user desktop, screen and input
  capabilities are removed and requests fail with `not_available`.
- **Secure-desktop access** for capture and input through the active input
  desktop, with held-input release across a transition and the session kept
  alive.
- The service starts and supervises a **LocalSystem agent** in the active
  console session. The installer sets the service account and the
  `%ProgramData%\PocketDesk` ACL.
- **Agent IPC** uses the ACL-restricted named pipe
  `\\.\pipe\PocketDeskAgent` with an authenticated session handle. A
  token-protected loopback TCP path is the fallback.
- New scripts: `packaging/install_service.ps1` and
  `packaging/uninstall_service.ps1`.

### Internet relay (experimental)

- Self-hostable **rendezvous and byte relay** in Python/aiohttp. The PC and the
  phone connect outbound. The relay forwards opaque end-to-end TLS bytes,
  never terminates TLS and holds no private keys.
- Signed registration proofs, signed single-use tokens, persistent
  identity-derived route ids, header auth, TLS requirement, clean-up and
  bounded state.
- **Limits and abuse checks:** frame size, byte rate, session byte cap, idle
  timeout, max relays per PC, layered pairing rate limits, and a remote kill
  switch.
- **LAN fallback** and relay retry with backoff when the relay or the local
  bridge fails.

### File transfer hardening

- **Credit-based flow control** with 256 KiB windows, client backpressure and
  larger off-loop writes.
- **Quotas and early rejection:** per-PC concurrency, per-device and total
  quotas, free-disk floor, and rejection at `file_begin`.
- A 500 MB relay upload passed SHA-256 verification locally with stable memory.
  The hosted physical-device check is still open.

### Packaging, release and CI

- **Android release signing** reads an external keystore from environment
  variables or GitHub secrets. A release build fails when they are missing and
  never falls back to the debug key.
- **Tag release workflow** (`.github/workflows/release.yml`) validates the tag
  against `server/pyproject.toml` and `mobile/pubspec.yaml`, builds the
  portable EXE and installer, builds and signature-verifies the signed APK,
  writes SHA-256 checksums, and publishes a GitHub prerelease only when all
  jobs pass. It checks the keystore, alias and passwords with `keytool` before
  the APK build.
- **CI:** Windows job now runs the secure-desktop, agent lifecycle, agent
  supervisor, relay and v2 tests. Windows packaging builds EXE and installer.
  CI on commit `9527778` passed on both `main` and `release/0.1.0-beta`,
  including `server-windows` and `windows-package`.
- `packaging/build_windows.ps1` now falls back to the `python` on `PATH` when
  `server/.venv` is absent.

## Fixes

- QA-001 to QA-005: input after typed text, stale screen taps after reconnect,
  monitor geometry per client, keyboard desync while offline, and key/shortcut
  ordering. QA-002 to QA-005 are verified; QA-001 needs a physical retest on
  the rebuilt EXE.
- Relay: keep exponential backoff after a failed local bridge connection;
  close nonce and replay-cache gaps; harden frame limits, slow peers, transfer
  expiry and shutdown.
- Files: credit and quota edge cases.
- Secure desktop: a caller error now propagates and the desktop restores. The
  `--agent` failure path exits with code 1 and shows no message box.
- Agent launch: find the Python launcher from the service host directory when
  the host is `pythonservice.exe`.
- Agent IPC: set `SECURITY_DESCRIPTOR` on the pipe `SECURITY_ATTRIBUTES`, so
  the ACL-restricted named pipe starts on Windows instead of falling back to
  loopback TCP. The Windows token-file test now checks the `icacls` entry on a
  temporary `ProgramData` path.
- Split oversized web, Flutter and server source files to stay under 400 lines.
- Release QA on 2026-12-25 (commit `59d689f`, QA-006–QA-011): fixed the web
  screen view crash (missing stats button), web pinch zoom accumulation,
  scroll-rail fling scaling, web background/stop/late-`screen_info` lifecycle,
  and allowed LAN `pair_request` to consume the QR code once; fixed windowed
  EXE startup on cp1252/null stdout (Unicode QR output) and made the Windows
  test suite portable (CRLF PEM fixtures, soak RSS, single-instance test
  isolation).
- Pairing compatibility (QA-012): QR pairing uses `POST /pair` with the device
  key first and upgrades to `hello_v2` when the server returns identity fields;
  manual codes try v2 `pair_request` first with a 3 s challenge timeout and
  fall back to v1 `/pair` only for old servers. Wrong codes and timeouts never
  retry on the second endpoint.

## New protocol and APIs

- Protocol v1: additive `pointer_abs` (`down` / `move` / `up`) and
  `tap_abs.b = middle`.
- Protocol v2: device keys, server identity keys, `challenge` and `hello_v2`,
  session grants, `pair_request` / `pair_ok`, `approve_request` /
  `session_approved`, permission and trust pushes, and file credit messages.
- New docs and specs: `PROTOCOL-V2.md`, `RENDEZVOUS-RELAY-API.md`,
  `ARCHITECTURE-REMOTE.md`, `M8-PLAN.md`, `V1-REGRESSION.md`, ADRs 0001–0008,
  and a threat-model review checklist in `docs/THREAT-MODEL.md` §8–§9.

## Known limitations and open release gates

These items are not done. Do not treat this beta as verified for them:

- The EXE and installer are unsigned. SmartScreen shows "unknown publisher".
- Secure desktop, lock screen, sign-in and UAC support is covered by Linux
  tests with fakes only. Real Windows 10/11 checks are open: service install,
  automatic LocalSystem agent start, pipe ACL, desktop capture and input, agent
  kill and tray indicators.
- No hosted relay deployment exists. The two-network check with a physical
  phone has not run. Hosting provider, domain, budget, signing key storage and
  kill-switch ownership are undecided.
- No signed release APK has been built yet. The signing secrets must be set in
  GitHub, and physical Android QA (camera QR, background, orientation, wake
  lock) is open.
- Clean Windows 10/11 install and uninstall has not been run on a clean
  machine.
- M8 physical-device QA, multi-monitor QA and real Windows idle/static-screen
  performance numbers are open.
- QA-001 needs a physical retest on the rebuilt EXE.
- The 8-hour unattended soak with idle expiry and reconnect cycles has not
  run. Only the local 30-minute stream soak passed.
- Threat-model review sign-off (`docs/THREAT-MODEL.md` §9.4) is not done.
- Not included: clipboard sync, audio streaming, PC-to-phone transfer,
  resumable transfers, iOS, and Windows code signing. PC-to-phone, resume,
  macOS/Linux server and automatic connection-quality presets are out of
  scope for 0.1.0.

## Release artifacts

The tag workflow builds and checksums these files. They exist only when the
workflow run is green:

| File | Contents |
|---|---|
| `PocketDesk.exe` | Portable Windows server (one file, tray, bundled web client) |
| `PocketDesk-0.1.0-Setup.exe` | Per-machine Windows installer with firewall rule |
| `PocketDesk-0.1.0-beta.apk` | Signed Android release APK |
| `SHA256SUMS.txt` | SHA-256 checksums of all released files |

Windows 10 and Windows 11 (x64) and Android 7.0+ are supported. Install steps
and troubleshooting are in `docs/USER_GUIDE.md`. Release steps for the
maintainer are in `docs/PACKAGING.md`.
