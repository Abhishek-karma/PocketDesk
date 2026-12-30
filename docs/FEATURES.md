# Feature Specs & Acceptance Criteria

All features run over the protocol in `PROTOCOL.md` (v1) and `PROTOCOL-V2.md`
(v2, LAN). Settings named here map to the configuration table in
`ARCHITECTURE.md`. The Flutter Android app is the only client. Requirements are
summarised in [`REQUIREMENTS.md`](REQUIREMENTS.md).

## F1. Pairing & connection
- Server shows QR + 6-digit code in the tray window and console.
- The app verifies the certificate fingerprint from the QR (or manual entry),
  then pairs in **< 3 s** via `POST /pair` + v2 `hello_v2` (or the v2
  `pair_request` manual flow).
- Client remembers the device key / server identity pin and reconnects automatically after Wi-Fi drop with exponential backoff: **1, 2, 4, 8, 10, 10, … s** (cap 10 s, ±20% jitter). Parsing `hello_ok` again is required before input resumes.
- If the PC address changes (DHCP/new Wi-Fi), reconnect browses `_pocketdesk._tcp` via mDNS and retries the discovered address while still enforcing the pinned TLS certificate and server identity fingerprints; the new address is saved after a verified handshake.
- mDNS lists nearby servers via `_pocketdesk._tcp` (TXT: name, version `v=1`, port — no codes or tokens).
- First connection from a newly paired device shows a non-blocking PC notification naming the device; Disconnect/Revoke are in the tray **Devices** menu.
- **Accept:** pair, kill Wi-Fi 10 s, restore → reconnects without re-pairing; revoked device cannot reconnect.

## F2. Touchpad / mouse
- One-finger drag = move; tap = left click; double tap (≤ 300 ms) = double click; tap-and-hold-drag = drag via `down`/`move`/`up`.
- Two-finger tap = right click; two-finger drag = scroll; pinch = `zoom`.
- On-screen left/right/middle buttons.
- Client-side settings: pointer sensitivity **0.5–3×** (default 1), scroll speed (default 1), natural scrolling (default on), haptics (default on). These are applied before sending; `move`/`scroll` arrive already scaled (`PROTOCOL.md` §4.1).
- **Accept:** pointer follows finger smoothly; input-to-cursor < 50 ms on LAN; scroll works in a browser and a PDF reader; rate limiter never trips during normal use.

## F3. Keyboard
- Text field uses the phone's native keyboard. The client sends only the newly committed suffix as `text` (≤ 256 chars per message), and sends `key` with `backspace` for deletions and `enter` for Return. If the field is cleared, send one `backspace` per removed character. Queued text chunks merge up to 256 chars and consecutive key presses use `key_batch` (≤ 64, capability-gated) in order, with client-side token buckets staying below the server `text`/`hotkey` rate limits so fast typing/deleting is not dropped and input is never reordered.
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
- **Accept:** a 500 MB file transfers intact (hash matches); `../../x.txt` and `payload.exe` are handled per `SECURITY.md`; the blocked extension list includes `.vbs .js .hta .lnk .jar .reg .com`.

## F7. System controls & tray
- Lock and sleep are opt-in (`allow_system_actions = false` by default); enabling in the PC UI adds the `system` cap and enables the phone buttons.
- Tray menu: show QR, show pairing code, connected devices (disconnect/revoke), "Revoke all", per-device permissions, settings, pause/resume, panic hotkey display, quit.
- Indicator colours/states per `SECURITY.md` §5; screen streaming shows an additional indicator.
- **Accept:** disabled by default; enabling in the PC UI enables the buttons on the phone; panic hotkey disconnects all clients and pauses the server.

## F8. Touchpad scroll rail (Milestone 8)
- A vertical rail on the right edge of the touchpad: 48 dp hit zone, 10 dp visible track, rounded thumb. It is a **relative** rail, not a position-accurate scrollbar — the thumb springs back on release because the PC does not report scroll position.
- Drag up/down sends `scroll` scaled by `scroll_speed`; direct manipulation (drag down = page down, `dy < 0`) regardless of natural scrolling. Two-finger scroll keeps the natural/traditional setting.
- Fling momentum decays over 0.5–1.5 s and is clamped below the pointer rate limit; touching the rail stops it. Haptic tick every 3 wheel steps.
- Using the rail never sends `move` (cursor stays put). Works in Flutter and web, portrait and landscape.
- Settings: rail speed 0.5–2× (default 1), inertia (default on), show rail (default on), haptics inherited.
- **Accept:** a 200 dp drag scrolls a long PDF/web page proportionally; no cursor movement; fling glides and stops on tap; 60 fps; a 10 s continuous drag produces no `rate_limited`; TalkBack/VoiceOver announces and operates the rail.

## F9. Screen view 2.0 — control (Milestone 8)
- Control/View segmented switch; default Control.
- Control: tap = left click; long-press 500 ms = right click; one-finger drag = `pointer_abs` down/move/up; two-finger drag = scroll; two-finger tap = right click; pinch = local zoom only.
- View: one-finger pan and pinch zoom the local image; no PC input. `Fit` / `1:1` buttons reset the transform.
- Precision loupe toggle: 2× magnifier with crosshair follows the finger; taps land at the crosshair; haptic on press.
- Toolbar: left/middle/right click, scroll up/down (hold to repeat), collapsible quick keys (Esc, Tab, Enter, Backspace, arrows, sticky Ctrl/Alt/Shift/Win), monitor picker, quality preset, fullscreen, stats.
- `pointer_abs` is valid only while streaming (`forbidden` otherwise); normalized `x/y` map into the streamed monitor rect; button state is paired and released on `up`, `screen_stop`, monitor change or disconnect. `tap_abs.b` gains `middle`.
- **Accept:** drag a window across the desktop from the phone; text is legible at the Sharp preset; taps land within 5 px at 2× zoom; right click works via long-press and two-finger tap; no stuck button after stop or Wi-Fi drop; View mode sends no pointer messages.

## F10. Screen streaming quality & lifecycle (Milestone 8)
- The Windows cursor is visible in frames (server config `screen_capture_cursor`, default on). UAC prompts, the lock screen and the sign-in screen are **not** controlled; the server runs as a normal-user tray app and never weakens or bypasses Windows security.
- Idle detection: unchanged frames are not encoded or sent; capture drops to 2 fps after 1 s idle and 1 fps after 10 s. Cursor-only movement streams at a capped 10 fps; large changes resume the requested fps immediately.
- Presets: Smooth (10 fps/40/0.4), Balanced (15/60/0.5, default), Sharp (20/80/0.75), Custom sliders. Values persist per device and are sent as `screen_update`; adaptive quality/fps from `PROTOCOL.md` §4.4 remains.
- Immersive fullscreen with landscape lock (where supported) and a screen wake lock while streaming; both release on stop, background or error.
- Streaming pauses when the app is backgrounded and auto-resumes after reconnect only if it was active (never after a manual stop).
- Stats overlay: fps, kbps, RTT, resolution, dropped frames; shows "idle" when frames are intentionally skipped.
- **Accept:** static desktop server CPU < 5% of one core (M7 measured ~49% while streaming); no visible freeze when content changes; 30-minute session has stable memory; Wi-Fi drop/reconnect resumes within 10 s; wake lock is released on stop.

## F11. Android share target (v1.1)
- Android registers `ACTION_SEND` and `ACTION_SEND_MULTIPLE` intent filters so sharing a photo or file via **Share → PocketDesk** opens the Files tab with the file(s) queued under their original display names (both cold start and warm start).
- Only `content://` stream URIs are accepted and streamed into private app cache with sanitized basenames and a 2 GiB cap.
- Upload uses the existing `file_begin` → `0x02` → `file_end` credit-mode flow with SHA-256 verification; cached copies are deleted after save or dismissal.
- **Accept:** share a photo or file from Android, tap **Upload**, and confirm it lands in `Received/` with a matching SHA-256 hash.

## F12. Manual clipboard text (v1.1)
- Keyboard screen provides **Send clipboard** and **Get clipboard** buttons. No automatic sync happens in the background.
- Unicode text (including emoji and `\r`/`\n`/`\t`) survives both ways up to 16,384 characters / 49,152 UTF-8 bytes. Oversized PC clipboard reads are truncated with `truncated: true`.
- Disabled when disconnected or when the `clipboard` cap is absent; v2 sessions require the `clipboard.text` permission.
- Contents are never logged or echoed in errors.
- **Accept:** send and fetch `Hello, World! ñ 😀 日本語` between phone and PC; logs contain zero occurrences of clipboard text.

## F13. Custom shortcuts (v1.1)
- Users can add, edit and delete custom hotkey buttons on the Keyboard screen.
- Labels: 1–32 printable characters. Keys: 2–4 unique lowercase keys from `PROTOCOL.md` §4.2 (≥ 1 modifier, ≤ 1 non-modifier; `Ctrl+Alt+Del` rejected).
- Persisted per device across restarts and re-validated on load; tapping sends `{"t":"hotkey","keys":[...]}` and clears sticky modifiers.
- **Accept:** add a shortcut, restart the app, verify it persists and fires; invalid keys are rejected.

## F14. System audio streaming (Windows loopback + Opus)
- Off by default. The phone **Media** tab shows a **System audio** section with **Start audio** / **Stop audio** and **Mute audio** when the server advertises the `audio` cap; v2 sessions also require the `audio.listen` permission (new key-paired devices get it by default; existing records and legacy tokens do not).
- Capture is Windows WASAPI **loopback** of the default playback device only — never microphone capture. 20 ms frames are encoded as Opus (48 kHz stereo) and sent as `0x03` binary frames with a sequence number.
- Buffers are bounded on both ends: the server keeps at most 3 queued frames (~60 ms) and drops the oldest; the Android decoder queue is similarly bounded and drops old packets. Input stays responsive and the latency target is under 200 ms.
- Stops on phone Stop, disconnect, revoke, losing `audio.listen`, server pause, panic/Stop all, server stop, or capture/playback error.
- **Accept:** start audio while a video plays on the PC, confirm sound on the phone with reasonable latency, mute locally without stopping capture, and confirm capture stops on Stop, disconnect, revoke and pause.

## Out of scope for v1 / v1.1
Internet relay, unattended access, UAC/lock/sign-in screen control, browser
client, gamepad emulation, remote file browser, automatic
background clipboard sync, iOS, multi-user accounts, Wayland, voice input,
PC→phone file transfer.

## UX principles
- Landscape for screen view; portrait for touchpad/keyboard.
- Always show connection status and RTT (ms) from the `ping` timestamp; if RTT > 300 ms, show "Poor connection".
- Errors are human-readable ("PC not reachable — are both devices on the same Wi-Fi?") and never expose tokens or codes.
- The app pins the certificate and server identity fingerprints automatically.
