# ADR-0009: Opt-in Windows Secure-Desktop Helper Service

- **Status:** Accepted and merged on `main` (`v0.1.2`, commit `499860c`). **Not yet verified** end-to-end across Windows 10/11 + phone matrix (see `docs/RELEASE-CHECKLIST.md` and `docs/adr/0010-audit-remediation-and-architecture.md` for audit remediations and remaining pre-sign-in/packaging gaps).
- **Date:** 2026-12-28

## Context

On Windows, a normal-user tray process cannot capture or inject input into the
secure desktop (`Winlogon`: lock screen, sign-in screen, and UAC prompts).
During real-device testing on Windows 11 (`feat/secure-desktop-proof`,
`b4100bc`), we proved that:

1. A `LocalSystem` worker launched into the active console session with
   `TOKEN_SESSION_ID` (`12`) and `TokenUIAccess = 1` (`26`) can capture the
   real 1920×1080 `Winlogon` lock screen via `mss` in ~41 ms (`is_black: false`).
2. `SendInput` returns `ERROR_ACCESS_DENIED (5)` if called after `mss`/GDI on
   the same thread or without `DESKTOP_ALL_ACCESS` (`0x01FF`), **but succeeds
   in-process** when run on a separate clean thread attached via
   `OpenInputDesktop(0, False, 0x01FF)` + `SetThreadDesktop`.
3. `pythonservice.exe` inside a Python venv needs the base Python and `pywin32`
   DLLs next to it (`Scripts\`) so SCM can start it as `LocalSystem` without
   relying on user `PATH`.

## Decision

Keep the normal-user tray app as the **only** network-facing process (single
TLS port 8765), and add an **optional**, zero-network Windows service
`PocketDeskHelper` (`LocalSystem`) supervising a console-session worker over a
hardened local named pipe `\\.\pipe\PocketDeskHelper`:

- **Default behavior unchanged:** when the helper service is not installed or
  the PC is on the normal `Default` desktop, PocketDesk uses direct
  `pynput`/`SendInput`/`mss` as before.
- **No network, no secrets, no files, no clipboard:** the helper has zero
  sockets, zero TLS/pairing keys, zero file-transfer handlers, zero shell
  execution, and zero clipboard access.
- **Named-pipe security:**
  - `PIPE_REJECT_REMOTE_CLIENTS` (`0x00000008`), `max_instances = 1`.
  - Restricted DACL: `SYSTEM` (`S-1-5-18`) and `Administrators`
    (`S-1-5-32-544`) full access, plus the active console user SID read/write
    only (never `Everyone`, `Users`, or `NETWORK`).
  - Client session check: verify `GetNamedPipeClientProcessId` belongs to the
    active console session.
  - 4-byte big-endian length prefix, 1 MiB hard cap, strict Pydantic schema
    and key allowlist on every request.
- **Separate worker threads:** capture (`mss` + JPEG) and input (`SendInput`
  only, never `pynput`) run on separate clean threads attached with `0x01FF`.
- **No stuck input:** pipe disconnect, error, or return to `Default` releases
  all held mouse buttons and modifier keys immediately.
- **No secret logging:** typed text, key names on text events, and screen
  frames are never written to disk or logs.

## Consequences

- Paired devices with `screen.view` / `input.pointer` / `input.keyboard` can
  view and control lock/UAC screens seamlessly when the helper is installed,
  with **zero wire-protocol changes** to the Android app.
- Normal-user `PynputMouse.move()` stops spamming `TypeError: NoneType` when
  the desktop is locked and no helper is available.
- Installing/removing `PocketDeskHelper` requires Administrator privileges;
  uninstalling removes the service cleanly.
