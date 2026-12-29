# PocketDesk v0.1.3 — Security audit hardening and Start with Windows toggle

PocketDesk v0.1.3 is a security- and reliability-hardening release covering
server authentication, atomic clipboard privacy checks, `PocketDeskHelper` pipe
and IPC validation, Android client/UI lifecycle fixes, and a per-user **Start
with Windows** toggle in Settings.

## Highlights

- **Start with Windows toggle (Settings):**
  - Adds a **Start with Windows** switch in the Windows desktop Settings view,
    backed by `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\PocketDesk`
    (no admin rights required; launches in the tray after sign-in).
  - Detects the installer's optional all-users `{commonstartup}` shortcut so it
    never registers a duplicate launch or reports a misleading state.
  - Uninstalling deletes the per-user `HKCU\...\Run\PocketDesk` value cleanly.
- **Server authentication, revocation, and pairing hardening:**
  - `hello_v2` now verifies the client-signed nonce against the server-issued
    per-socket `challenge.nonce` using constant-time comparison.
  - Revoked or missing device records now fail closed (`frozenset()`) in
    permission checks and re-verify before completing auth.
  - Key-paired devices can no longer downgrade to v1 `hello` (`4403 forbidden`).
  - Pre-auth WebSocket frames are capped at 5 attempts (`4413`); paused servers
    reject pre-auth `pair_request`/`hello` and clear active pairing flows/QR
    temp files; `POST /pair` validates `public_key` before consuming the code.
  - v1 `ping` keepalives keep authenticated sessions alive past the 15 s idle
    window; `server_identity.key` enforces owner-only ACLs via
    `System32\icacls.exe` and the process token SID on Windows.
- **Clipboard privacy:**
  - Manual `clipboard_get` now enforces sensitivity/exclusion checks alongside
    `clipboard_watch`.
  - Windows clipboard reads check exclusion flags and `CF_UNICODETEXT` inside
    one atomic `OpenClipboard()`/`CloseClipboard()` lock; `_last_seq` advances
    only after a confirmed read or skip.
- **Optional `PocketDeskHelper` and packaging hardening:**
  - Named pipe uses `FILE_FLAG_FIRST_PIPE_INSTANCE`, Medium-IL mandatory label,
    `SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION`, and client-side
    `S-1-5-18` server SID verification.
  - Helper worker refuses capture/input on the `Default` desktop on Windows,
    verifies log directory/file ownership, handles oversized frames with
    `too_large`, and locks held-input tracking.
  - Strict IPC validation rejects `NaN`/`Infinity`, lone surrogates, duplicate
    virtual-key aliases (`["win", "cmd"]`), unbounded rects, and deeply nested
    JSON.
  - `helper_install.ps1` verifies ownership/reparse points on Python/venv/base
    paths before executing and configures SCM failure recovery; uninstaller
    waits for `STOPPED` and removes `%ProgramData%\PocketDesk-Helper`.
- **Android client and UI fixes:**
  - Tightened TLS probe timeouts, `TlsException`/`HttpException` handling,
    half-open pong timeout detection, strict v2 `challenge`/`hello_ok` identity
    verification, and `4403`/`4426` close handling.
  - Fixed `ClipboardBar` ack ordering and unrelated error filtering,
    `MediaScreen` disconnected state, `HomeShell` side effects and banner
    contrast, `SettingsScreen` "Forget this PC" route pop, `FilesScreen`
    capability/picker guards, `TouchpadScreen`/`ScrollRail` offline guards,
    `DeviceKeyService` concurrency race, `MdnsDiscovery` cleanup, and
    `MainActivity` share copying/intent cleanup/`allowBackup="false"`.
- **Documentation & checklists:**
  - Updated `README.md`, `AGENTS.md`, `REQUIREMENTS.md` (status matrix),
    `ARCHITECTURE.md`, `SECURITY.md`, `THREAT-MODEL.md`, `ROADMAP.md`, and
    added `docs/RELEASE-CHECKLIST.md`, `docs/WINDOWS-RECOVERY.md`, and
    `docs/adr/0010-audit-remediation-and-architecture.md`.

## Notes

- **Verified by CI:** Linux `server` (`ruff`, `mypy`, `pytest`, `pip-audit`),
  `server-windows` (`pytest` on Windows), `windows-package` (`PocketDesk.exe`
  + `PocketDesk-0.1.3-Setup.exe` + checksums), `mobile` (`flutter analyze`,
  `flutter test`, debug APK), and `android-release-verify` (signed release APK).
- **Still unverified on physical hardware:** clean Windows 10/11 install,
  upgrade, and uninstall; live **Start with Windows** sign-in launch;
  physical Android camera/QR/reconnect/share tests; and full end-to-end
  `PocketDeskHelper` lock/UAC/multi-session tests (see
  `docs/RELEASE-CHECKLIST.md`).
- **Known limits:** Windows EXEs remain unsigned (SmartScreen warning).
  `PocketDeskHelper` is still opt-in via PowerShell scripts rather than bundled
  into the installer. Pre-sign-in unattended access and internet relay remain
  planned long-term milestones (`docs/adr/0010-audit-remediation-and-architecture.md`).
