# Feature Specs & Acceptance Criteria

All features run over the protocol in `PROTOCOL.md`. Settings named here map to the configuration table in `ARCHITECTURE.md`. The web client (Phase A) and Flutter app (Phase B) implement the same behaviour; Flutter adds strict TLS pinning and secure storage.

## F1. Pairing & connection
- Server shows QR + 6-digit code in the tray window and console.
- QR opens the web landing page with `code` and `fp`; the user verifies the fingerprint (web) or the app pins it (Flutter), then pairs in **< 3 s**.
- Client remembers the server token and reconnects automatically after Wi-Fi drop with exponential backoff: **1, 2, 4, 8, 10, 10, … s** (cap 10 s, ±20% jitter). Parsing `hello_ok` again is required before input resumes.
- mDNS lists nearby servers via `_pocketdesk._tcp` (TXT: name, version `v=1`, port — no codes or tokens).
- First connection from a newly paired device shows a non-blocking PC notification with Disconnect/Revoke actions.
- **Accept:** pair, kill Wi-Fi 10 s, restore → reconnects without re-pairing; revoked device cannot reconnect.

## F2. Touchpad / mouse
- One-finger drag = move; tap = left click; double tap (≤ 300 ms) = double click; tap-and-hold-drag = drag via `down`/`move`/`up`.
- Two-finger tap = right click; two-finger drag = scroll; pinch = `zoom`.
- On-screen left/right/middle buttons.
- Client-side settings: pointer sensitivity **0.5–3×** (default 1), scroll speed (default 1), natural scrolling (default on), haptics (default on). These are applied before sending; `move`/`scroll` arrive already scaled (`PROTOCOL.md` §4.1).
- **Accept:** pointer follows finger smoothly; input-to-cursor < 50 ms on LAN; scroll works in a browser and a PDF reader; rate limiter never trips during normal use.

## F3. Keyboard
- Text field uses the phone's native keyboard. The client sends only the newly committed suffix as `text` (≤ 256 chars per message), and sends `key` with `backspace` for deletions and `enter` for Return. If the field is cleared, send one `backspace` per removed character.
- Special-key bar: Esc, Tab, Ctrl, Alt, Shift, Win, arrows, F1–F12, Del, Home, End, PgUp/PgDn.
- Sticky modifiers: tap Ctrl then C → `hotkey: ["ctrl","c"]`; modifier stays lit until used or tapped again.
- Shortcut presets: Copy, Paste, Undo, Alt+Tab, Win+D. Ctrl+Alt+Del is **not** supported (OS-restricted).
- Unicode is injected by the platform mechanism in `PROTOCOL.md` §7, not by key-name translation.
- **Accept:** typing `Hello, World! ñ 😀` lands correctly in Notepad; `powershell` as a `key` name is rejected with `bad_key`.

## F4. Screen view
- Client sends `screen_start` / `screen_update` / `screen_stop`; server streams `0x01` JPEG frames per `PROTOCOL.md`.
- Defaults: 15 fps, quality 60, scale 0.5, monitor 1. Adaptive quality per `PROTOCOL.md` §4.4 (drop by 10 when ack lag > 3; recover by 5 after 3 s of lag ≤ 1).
- `screen_info` supplies desktop size, scaled size and the monitor rect; tap on the view sends `tap_abs` in that rect. Long-press (**500 ms**) = right click.
- Pinch-to-zoom changes only the local view, not the PC.
- Monitor selection when `monitors > 1`.
- **Accept:** 1080p desktop viewable at ≥ 10 fps on typical home Wi-Fi; PC CPU < 25% at defaults; tap-to-click lands within 5 px of the tapped point.

## F5. Media & presentation remote
- Buttons: play/pause, next, prev, volume ±, mute.
- Presentation mode: next (`pagedown`), prev (`pageup`), start (`f5`), end (`esc`), blank (`b`), with large on-screen buttons. Optional Android volume-key-as-next.
- Tray and UI show a clear "Presentation mode" state so media keys are not sent accidentally.
- **Accept:** controls work in PowerPoint/Google Slides and Spotify/YouTube.

## F6. File transfer (phone → PC)
- Pick one or more files, upload with progress from `file_progress`; resume is not in v1.
- `file_begin` → `0x02` chunks → `file_end`; SHA‑256 verified; saved to `~/PocketDesk/Received/` with the sanitizer in `SECURITY.md` §8.
- PC notification on completion with sanitized name and size; failure shows a readable error (`too_large`, `checksum_mismatch`, `forbidden`).
- **Accept:** a 500 MB file transfers intact (hash matches); `../../x.txt` and `payload.exe` are handled per `SECURITY.md`.

## F7. System controls & tray
- Lock and sleep are opt-in (`allow_system_actions = false` by default); enabling in the PC UI adds the `system` cap and enables the phone buttons.
- Tray menu: show QR, connected devices (disconnect/revoke), "Revoke all", settings, pause/resume, panic hotkey display, quit.
- Indicator colours/states per `SECURITY.md` §5; screen streaming shows an additional indicator.
- **Accept:** disabled by default; enabling in the PC UI enables the buttons on the phone; panic hotkey disconnects all clients and pauses the server.

## Out of scope for v1
Gamepad emulation (removed from scope), audio streaming, remote file browser, clipboard sync (candidate v1.1), multi-user accounts, internet relay, Wayland, voice input, PC→phone file transfer.

## UX principles
- Landscape for screen view; portrait for touchpad/keyboard.
- Always show connection status and RTT (ms) from the `ping` timestamp; if RTT > 300 ms, show "Poor connection".
- Errors are human-readable ("PC not reachable — are both devices on the same Wi-Fi?") and never expose tokens or codes.
- The web client requires the one-time "I verified this fingerprint" step before storing a token; the Flutter app does this automatically via pinning.
