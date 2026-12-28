# PocketDesk v0.1.2 — Secure desktop helper, upload reconnect fix, and cursor polish

PocketDesk v0.1.2 adds opt-in Windows lock-screen, sign-in, and UAC prompt
control via the zero-network `PocketDeskHelper` service, fixes Android
file-upload disconnects triggered by aggressive background power management,
and keeps the Windows cursor visible after typing/unlocking.

## Highlights

- **Opt-in Windows secure-desktop helper (`PocketDeskHelper`):**
  - Keeps the normal-user tray/GUI app as the **only** network listener (port
    8765 TLS).
  - Zero-network `LocalSystem` supervisor launching a console-session worker
    with `TokenUIAccess = 1` over the ACL-restricted named pipe
    `\\.\pipe\PocketDeskHelper` (`PIPE_REJECT_REMOTE_CLIENTS`,
    `max_instances = 1`, `SYSTEM`/`Administrators`/active-console-user DACL,
    same-session client PID check, 1 MiB cap, strict Pydantic + `ALLOWED_KEYS`).
  - Isolates capture (`mss`) and input (`SendInput`) onto separate clean
    `0x01FF`-attached threads (proven on real Windows 11 `Winlogon`).
  - Routes `DesktopKind.NONE` (what normal-user processes receive on
    `Winlogon`/UAC) cleanly through the helper and falls back on `BitBlt`
    races during desktop switches.
  - Releases all held mouse buttons and modifier keys on disconnect, error,
    or unlock.
  - Added rotating 1 MiB logs (`helper_service.log`, `helper_worker.log`),
    preset scale/quality forwarding, duplicate-hotkey rejection, and held-`Ctrl`
    safety during zoom.
  - Installer uninstall hook stops and deletes `PocketDeskHelper` if present.
- **Cursor visibility fix (`SendInput` relative move):**
  - `PynputMouse.move()` now uses a private `WinDLL("user32")`
    `SendInput(MOUSEEVENTF_MOVE)` call (QA-001 safe) so Windows clears
    `SPI_GETMOUSEVANISH` ("Hide pointer while typing") immediately when moving
    the cursor or unlocking from the password screen.
- **Android file upload reconnect fix:**
  - `DeskClient.reconnectIfNeeded()` reconnects immediately on app resume (or
    pings a silently frozen socket) so returning from the system file picker
    does not stall on `"Connection lost"`.
  - `FilesScreen` disables upload with **`Waiting to reconnect…`** while
    offline, auto-starts files picked via the in-app **`Send files`** button,
    keeps Android **Share → PocketDesk** items manual (**`Ready`**), and aborts
    in-flight uploads cleanly on disconnect (`abortPending()`).
- **Review cleanup:** removed obsolete Step 2 `proof_*` runner files and
  updated `docs/REQUIREMENTS.md` and `docs/adr/0009-secure-desktop-helper.md`.

## Notes

- `PocketDeskHelper` is currently installed/removed opt-in via
  `packaging\helper_install.ps1` and `packaging\helper_remove.ps1` from an
  Administrator PowerShell (not yet bundled as a separate service EXE inside
  `PocketDesk-0.1.2-Setup.exe`).
- Without `PocketDeskHelper` installed, PocketDesk runs identically as a
  normal-user tray app and suppresses `pynput`'s `NoneType` traceback spam on
  locked desktops.
