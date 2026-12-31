# PocketDesk v0.1.7 — Bundled Opus audio & built-in secure-desktop helper in single EXE

PocketDesk v0.1.7 ships **both** system audio (`opus.dll`) and the optional
secure-desktop helper (`PocketDeskHelper`) inside the single Windows
`PocketDesk.exe` and `PocketDesk-0.1.7-Setup.exe` — no PowerShell scripts, no
Python venv, and no extra DLL downloads needed.

## Highlights

- **System audio works out of the box (Windows):**
  - CI/release builds now compile a standalone x64 static-CRT `opus.dll` from
    the official SHA-256-verified `xiph/opus` `v1.5.2` source tarball
    (`packaging/build_opus.ps1`) and bundle it inside `PocketDesk.exe`.
  - The server now exposes `sys._MEIPASS` and the executable directory on
    `PATH` before importing `opuslib`, so `ctypes.util.find_library('opus')`
    finds the bundled DLL automatically and advertises the `audio` capability.
  - Missing audio libraries now log a clear `WARNING` instead of failing
    silently at `DEBUG`.
- **Single-EXE secure-desktop helper (`PocketDeskHelper`):**
  - `PocketDesk.exe` now supports `--helper-service` (Windows SCM
    `LocalSystem` host via `servicemanager`) and `--helper-worker` (console
    session worker) directly, bypassing the tray mutex, GUI, and network stack.
  - `PocketDesk-0.1.7-Setup.exe` adds the **Enable secure desktop control
    (lock screen, sign-in, and UAC prompts)** task (checked on first install,
    remembered on upgrades) to register/update/start `PocketDeskHelper`
    pointing to `PocketDesk.exe --helper-service`.
  - Upgrades stop `PocketDeskHelper` first before stopping `PocketDesk.exe`,
    preventing file-lock errors during replacement.

## Security notes

- The network listener remains in the normal-user tray process only; the
  `PocketDeskHelper` service and worker have zero network sockets, zero
  pairing/TLS keys, and communicate only over the ACL-restricted local named
  pipe `\\.\pipe\PocketDeskHelper`.
- On Windows, the executable and installer are not yet Authenticode-signed
  (SmartScreen warning is expected).
