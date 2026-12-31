# PocketDesk v0.1.8 — Secure-desktop pipe verification fix & clear audio errors

PocketDesk v0.1.8 fixes a bug that prevented the normal-user tray app from
connecting to the `LocalSystem` `PocketDeskHelper` service installed by
`0.1.7`, and reports actionable error messages when no Windows playback device
is connected for system audio streaming.

## Highlights

- **Secure-desktop helper connection fix:**
  - `verify_server_is_system()` previously relied solely on `OpenProcess`
    against the `LocalSystem` worker PID, which Windows rejects with
    `ERROR_ACCESS_DENIED (5)` from a normal-user tray process.
  - On `ERROR_ACCESS_DENIED`, the client now verifies the named pipe object's
    kernel owner SID via `GetSecurityInfo` is `LocalSystem` (`S-1-5-18`) or
    `Administrators` (`S-1-5-32-544`), which an unprivileged process cannot
    assign.
  - `HelperClient` now logs `PermissionError` refusals at `WARNING`.
- **Clearer system-audio diagnostics:**
  - `WasapiLoopbackCapture.open()` now converts COM `0x80070490`
    (`ERROR_NOT_FOUND`) into a clear message when no speaker or headphones are
    connected on the PC.
  - `AudioStreamHandler` now logs the full failure reason and sends a helpful
    message to the phone instead of generic `"audio capture failed"`.

## Notes

- Tested live against the running `0.1.7` `PocketDeskHelper` service on Windows
  11 (`PingReq` returned `ok=True`, `desktop='active'`, `session_id=1`).
- System audio requires an active Windows playback device (speakers or
  headphones connected and enabled in Windows Sound settings).
- On Windows, the executable and installer are not yet Authenticode-signed
  (SmartScreen warning is expected).
