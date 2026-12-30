# Requirements and Acceptance Criteria

PocketDesk v1 is a **LAN-only phone remote for your own PC**: one Android
(Flutter) app and one Windows server running as a normal-user tray app. The
phone and the PC are on the same private network. There is no internet relay,
no unattended access, no browser client and no cloud account.

Each requirement below has testable acceptance criteria. Automated coverage is
named where it exists; anything that needs a physical phone, a real network
drop or real Windows input stays a **manual** check in
[`TESTING.md`](TESTING.md) and is not marked verified by automated runs.

## R1. Pair once by QR or manual code; reconnect automatically

**Behaviour**
- The PC shows a QR payload
  `https://<ip>:<port>/?code=<6-digit>&fp=<cert-sha256>` and a manual pairing
  code. Codes are 6 digits, expire after 120 s and are single-use.
- The Android app pairs with the QR payload or by entering address, port,
  6-digit code and the 64-character certificate fingerprint.
- Pairing binds the phone's device public key to a PC-side device record
  (`%APPDATA%\PocketDesk\devices.json`). The app stores its private device key
  in secure storage and pins the server identity fingerprint; it does not keep a
  reusable bearer token for new pairings.
- After pairing, the app reconnects automatically without re-pairing:
  exponential backoff `1, 2, 4, 8, 10, 10 … s` (cap 10 s, ±20 % jitter). The
  app must receive `hello_ok` again before input resumes. If the PC IP changed,
  the app rediscovers it over mDNS (`_pocketdesk._tcp`) and retries candidates
  only if the pinned certificate and server identity fingerprints match.
- Pairing is rate-limited: 5 wrong codes burn the code; 5 failures from one
  source within 5 minutes lock that source for 5 minutes; global limit 20
  pairing requests per minute per PC.

**Acceptance criteria**
- [ ] Fresh QR or manual pairing completes in under 3 s. *(manual, physical phone)*
- [ ] Wrong code → `auth_failed`; 5 wrong codes burn the code; an expired or
      already-used code fails; the sixth attempt → `rate_limited`.
- [ ] Kill Wi-Fi for 10 s and restore: the app reconnects without re-pairing.
      *(manual; reconnect logic covered by widget tests)*
- [ ] A revoked device fails with `auth_failed` on the next connect; a live
      socket for that device is closed on revoke.
- [ ] QR and manual pairing both succeed against the current server, and the
      v1 fallback works for older servers. *(QA-011, QA-012)*
- [ ] A certificate fingerprint mismatch is rejected by the app before any
      `hello`/`hello_v2` is sent.

## R2. Touchpad and keyboard, including Unicode and shortcuts

**Behaviour**
- Touchpad: one-finger move, tap = left click, double tap = double click,
  tap-and-hold drag, two-finger tap = right click, two-finger scroll, pinch
  zoom, on-screen left/right/middle buttons, and the scroll rail.
- Keyboard: native phone text input is sent as `text` (≤ 256 characters per
  message), deletions as `backspace`, Return as `enter`; special-key bar
  (Esc, Tab, Ctrl, Alt, Shift, Win, arrows, F1–F12, Del, Home, End, PgUp/PgDn),
  sticky modifiers and shortcut presets (Copy, Paste, Undo, Alt+Tab, Win+D).
- Unicode text is injected with the platform Unicode mechanism; key names are
  restricted to the allowlist (`bad_key` otherwise).
- Rate limits: pointer 200/s, text (`text`, `key`) 20/s, hotkey 10/s, other
  20/s.

**Acceptance criteria**
- [ ] Typing `Hello, World! ñ 😀` in Notepad lands correctly on the PC. *(manual)*
- [ ] Backspace, Enter, arrow keys, sticky Ctrl+C and Win+D work. *(manual)*
- [ ] `key` with `k:"powershell"` → `bad_key`.
- [ ] After typing text, click buttons, backspace, scroll and zoom keep working
      (QA-001 regression test present and passing).
- [ ] No stuck mouse button or key after lift, disconnect, pause/panic or
      screen stop.
- [ ] Input-to-cursor latency ≤ 50 ms on 5 GHz Wi-Fi. *(manual)*

## R3. View and control the screen

**Behaviour**
- The phone starts, updates and stops a JPEG screen stream (`screen_start`,
  `screen_update`, `screen_stop`, `screen_ack`; binary `0x01` frames ≤ 512 KiB).
- Defaults 15 fps, quality 60, scale 0.5 with adaptive quality; presets
  Smooth/Balanced/Sharp/Custom; cursor visible in frames; idle frames skipped.
- Control mode sends `tap_abs`/`pointer_abs` mapped into the streamed monitor
  rect; long-press = right click; drag, two-finger scroll, two-finger tap;
  View mode sends no pointer messages; precision loupe; multi-monitor selection.
- Fullscreen/landscape/wake lock while streaming; pause on background and
  auto-resume after reconnect only if streaming was active; a stream error
  resets the view to inactive.

**Acceptance criteria**
- [ ] 1080p desktop is viewable at ≥ 10 fps on typical home Wi-Fi; PC CPU
      < 25 % at defaults; static desktop < 5 % of one core. *(manual/perf)*
- [ ] A tap lands within 5 px of the tapped point; a drag moves a window and
      releases the button on lift, `screen_stop`, monitor change and
      disconnect. *(manual)*
- [ ] Two clients streaming different monitors each get taps mapped into their
      own monitor.
- [ ] View mode sends no input messages; a stream error returns to inactive.
- [ ] Lock screen, sign-in screen and UAC secure desktop are controlled **only**
      when the optional zero-network `PocketDeskHelper` service is installed
      (`docs/adr/0009-secure-desktop-helper.md`); without it, the normal-user
      tray app never weakens or bypasses Windows security.

## R4. Media and presentation keys

**Behaviour**
- Media: play/pause, next, previous, volume +/-, mute.
- Presentation: next (`pagedown`), previous (`pageup`), start (`f5`), end
  (`esc`), blank (`b`), with a visible presentation state.

**Acceptance criteria**
- [ ] Media keys work in Spotify/YouTube and presentation keys work in
      PowerPoint/Google Slides. *(manual)*
- [ ] Media/presentation messages are on the key allowlist and rate-limited.

## R5. Phone-to-PC file upload with SHA-256 verification

**Behaviour**
- `file_begin` → `0x02` chunks → `file_end`; the server verifies the SHA-256
  digest and rejects a mismatch (`checksum_mismatch`), deleting the partial
  file.
- Files are written only inside `~/PocketDesk/Received/`; filenames are
  sanitized (control/bidi rejection, basename, traversal removal, invalid
  characters, reserved Windows names, 255-byte truncation, collision suffixes)
  and never overwrite.
- Maximum file size is 2 GiB (checked at `file_begin`), at most 2 concurrent
  transfers, per-device and total quotas and a free-disk floor are enforced,
  and an abandoned upload is discarded after the idle timeout.
- Blocked executable extensions (unless `allow_executables = true`):
  `.exe .bat .cmd .ps1 .msi .scr .vbs .js .hta .lnk .jar .reg .com` →
  `forbidden`.
- Progress is reported at most once per 500 ms per transfer; the PC is notified
  on completion with the sanitized name and size.

**Acceptance criteria**
- [ ] A large file transfers intact and its SHA-256 matches. *(500 MB manual;
      chunks/checksum automated)*
- [ ] `../../x.txt`, `..\..\x.txt`, `C:\x.txt`, `CON.txt` and a 300-character
      name are sanitized/rejected per `SECURITY.md` §8.
- [ ] `payload.exe` and **every** blocked extension above return `forbidden`
      with default settings (automated test per extension).
- [ ] Wrong `sha256` on `file_end` → `checksum_mismatch` and no partial file.
- [ ] Oversized chunk > 65,536 B → close 4409; disconnected mid-transfer deletes
      only that connection's partial files.

## R6. PC shows connected devices and can disconnect or revoke them; panic hotkey stops everything

**Behaviour**
- The tray/GUI lists paired devices and connected devices, with **Disconnect**
  (closes that live socket) and **Revoke** (removes the device record and closes
  live sessions), plus **Revoke all**.
- Panic hotkey `Ctrl+Alt+Shift+P` (configurable) disconnects all clients,
  releases held input and pauses the server: WS and `/pair` refuse new
  connections until **Resume** from the tray or a restart.
- The tray shows idle / waiting / connected / presenting / paused states.

**Acceptance criteria**
- [ ] Revoking a live device closes its session in under 2 s and the next
      connect fails with `auth_failed`.
- [ ] Disconnect closes only that device's live socket.
- [ ] Panic disconnects all clients, releases held input and the server refuses
      new connections until resumed.
- [ ] "Revoke all" clears the device store and closes all live sessions.
- [ ] Tray indicator shows the connected device name while a session is live.
      *(manual, Windows tray)*

## v1.1 additions (LAN-only)

### R7. Android share target

**Behaviour**
- PocketDesk registers Android `ACTION_SEND` and `ACTION_SEND_MULTIPLE` intent
  filters so sharing a file or photo from another app queues it in the Files
  tab (both cold start and warm start).
- Only `content://` stream URIs are copied into a private app cache folder
  using a sanitized basename and streaming copy; files larger than the 2 GiB
  upload limit are rejected.
- Uploads use the existing `file_begin` → `0x02` → `file_end` flow with
  credit-based backpressure and SHA-256 verification. Temporary cached copies
  are removed after upload completes or the queued item is dismissed.

**Acceptance criteria**
- [ ] Sharing a photo or file via "Share → PocketDesk" opens the Files tab
      with the item queued under its original display name. *(manual, Android)*
- [ ] Uploading the shared item saves it in `Received/` with a matching
      SHA-256 hash. *(manual, Android + Windows)*
- [ ] Non-`content://` URIs, empty/missing streams and oversized files (> 2 GiB)
      are rejected without crashing.
- [ ] Shared-file payload parsing and queue/cleanup handling are covered by
      automated Flutter unit/widget tests.

### R8. Manual clipboard text

**Behaviour**
- Explicit button-tap actions on the phone Keyboard screen only:
  **Send clipboard** (`clipboard_set`) and **Get clipboard** (`clipboard_get`
  → `clipboard_data`). No automatic clipboard sync occurs on connect, focus
  or background resume.
- Unicode text (including emoji/surrogate pairs and `\r`, `\n`, `\t`) is
  preserved both ways up to 16,384 characters and 49,152 UTF-8 bytes; lone
  surrogates and other control characters are rejected with `bad_message`.
  Oversized PC clipboard reads are safely truncated with `truncated: true`.
- Access requires the `clipboard` server capability and, on v2 sessions, the
  `clipboard.text` device permission. Existing v0.1.0 device records do not
  receive `clipboard.text` automatically; enable it in the tray or re-pair.
- Rate-limited in the `clipboard` bucket (10 msg/s).
- Clipboard contents are **never** written to server logs, audit logs, error
  messages or mobile logs.

**Acceptance criteria**
- [ ] `clipboard_set` and `clipboard_get` preserve ASCII, accented characters,
      CJK and emoji (e.g. `Hello, World! ñ 😀 日本語`) both ways.
      *(automated with fake backend; Windows real clipboard manual)*
- [ ] No clipboard message is sent unless the user taps **Send clipboard** or
      **Get clipboard**.
- [ ] Lone surrogates, NUL/control characters and strings exceeding 16,384
      characters or 49,152 UTF-8 bytes return `bad_message` without echoing text.
- [ ] Without `clipboard.text` permission, `clipboard_set` and `clipboard_get`
      return `forbidden`; exceeding the rate limit returns `rate_limited`.
- [ ] Captured server logs and audit log contain zero occurrences of sentinel
      clipboard text.

### R9. Custom shortcuts

**Behaviour**
- Users can create, edit and delete custom hotkey buttons on the Keyboard
  screen. Each shortcut has a trimmed label (1–32 printable characters) and
  2–4 unique lowercase keys from the `PROTOCOL.md` §4.2 allowlist (at least
  1 modifier and at most 1 non-modifier; `Ctrl+Alt+Del` rejected).
- Shortcuts persist across app restarts in per-device settings and are
  re-validated on load so tampered/invalid entries are dropped.
- Tapping a custom shortcut sends the existing `hotkey` message and clears
  sticky modifiers.

**Acceptance criteria**
- [ ] Custom shortcuts persist across restart and remain editable/deletable.
      *(automated widget/unit tests; manual device restart check)*
- [ ] Disallowed keys (e.g. `powershell`), missing modifiers, > 1 non-modifier,
      duplicates and `Ctrl+Alt+Del` are rejected with a readable error.
- [ ] Tapping a saved shortcut sends `{"t":"hotkey","keys":[...]}`.

### R10. PC system audio streaming (Windows loopback + Opus)

**Behaviour**
- Off by default. The Media tab exposes **Start audio** / **Stop audio** and a
  local **Mute audio** toggle when the server advertises the `audio` cap.
- Capture uses Windows WASAPI loopback of the default playback device only
  (no microphone) and encodes 20 ms Opus frames (48 kHz stereo) as `0x03`
  binary frames.
- Adds the `audio.listen` permission, not granted automatically to existing
  records or legacy tokens; new key-paired devices receive it by default.
- Buffers are bounded and drop old audio to target < 200 ms latency without
  blocking input; the stream stops on Stop, disconnect, revoke, permission
  removal, server pause and panic/Stop all.

**Acceptance criteria**
- [ ] Existing devices without `audio.listen` get `forbidden` and see the
      permission hint; enabling the permission lets Start work.
- [ ] Start produces ordered `0x03` Opus frames; Stop, disconnect, revoke,
      permission removal, pause and panic all stop the capture stream.
- [ ] Queue overflow drops oldest frames and demo frames remain ordered.
- [ ] Physical Windows WASAPI loopback + Android Opus playback latency and
      audio quality are verified on real devices. *(manual)*

## Security invariants (apply to all requirements)

- **TLS only:** one self-signed TLS listener on port 8765; TLS 1.2 minimum,
  1.3 preferred; no plaintext fallback.
- **Certificate pinning:** the app verifies the certificate fingerprint (and
  v2 server identity fingerprint) before sending `hello`/`hello_v2`; a mismatch
  is rejected (close 4426 on a v2 identity change).
- **Private networks only:** source addresses must be LAN/loopback
  (`10/8`, `172.16/12`, `192.168/16`, `169.254/16`, `fc00::/7`, `fe80::/10`,
  `127/8`, `::1`); foreign sources are refused before HTTP/WS handling; the
  server refuses to start with no private interface.
- **Auth gate:** the first WS message must authenticate within 5 s; no message
  within 15 s on an authenticated socket closes 4000; unauthenticated sockets
  receive nothing.
- **Rate limits:** per-bucket limits on pairing, input, clipboard, screen,
  files and messages (`SECURITY.md` §7, §9); repeated abuse closes 4413.
- **No secrets in logs:** tokens, pairing codes, private keys, clipboard
  contents and typed text are never logged.
- **No background outbound calls:** no telemetry, STUN/TURN, relay or background
  phone-home. The only outbound exception is an explicit user-initiated
  "Check for updates" request to GitHub Releases with HTTPS host allowlisting
  and SHA-256 verification.

## Feature status matrix (verified against `main` at `a484c7d`)

Every feature uses exactly one of the six status categories:
`Implemented and merged`, `Implemented but unmerged`, `Partially implemented`,
`Designed but not implemented`, `Tested and verified`, or `Blocked or deferred`.

| Feature | Status | Evidence / Remaining gap |
|---|---|---|
| LAN TLS + cert/identity pinning + pairing (R1) | Implemented and merged | Automated tests green; physical phone/clean Windows checks still open. |
| Touchpad, scroll rail, Scroll toggle, quick actions, 3-step guide (R2) | Implemented and merged | Automated Flutter tests green (`360 dp @ 200%` + landscape); physical latency/feel unverified. |
| Keyboard Unicode, sticky modifiers, custom shortcuts (R2, R9) | Implemented and merged | `SendInput` cursor-visibility fix merged in `v0.1.2`; physical Unicode/IME test open. |
| Screen view & control (R3) | Implemented and merged | JPEG streaming, loupe, presets, multi-monitor; physical 30-min soak & multi-monitor QA open. |
| Media & presentation keys, opt-in Lock/Sleep (R4) | Implemented and merged | `MediaScreen` `connected` prop gap fixed in audit remediation; physical app test open. |
| Phone → PC file upload + SHA-256 + quotas + Share target (R5, R7) | Implemented and merged | Picker reconnect fix in `v0.1.2`; 500 MB real transfer & async share copy open. |
| Clipboard text (**Paste on PC**, **Copy from PC**, opt-in foreground auto-sync) (R8) | Implemented and merged | Atomic Windows sensitivity check & manual `clipboard_get` sensitivity gap fixed in audit remediation; real password-manager check open. |
| System audio streaming (`audio.listen`, WASAPI loopback + Opus) (R10) | Implemented and merged | Fake-backend server + Flutter widget tests green; real Windows WASAPI/Opus + Android playback verification open. |
| PC desktop window (`pywebview`/WebView2) & tray control (R6) | Implemented and merged | Bundled & CI-built; real Windows 10/11 WebView2 & missing-runtime dialog unverified. |
| User-triggered updater (GitHub Releases + SHA-256) | Partially implemented | Opt-in check/download/verify on Windows & check/link on Android; Windows EXEs are not yet Authenticode-signed. |
| Secure-desktop helper (`PocketDeskHelper`, lock/UAC) (R3) | Partially implemented | Merged on `main` (`v0.1.2`) as dev-script opt-in; missing bundled signed EXE, pre-sign-in support, per-device `desktop.secure` file, and security hardening (ADR-0010). |
| Pre-sign-in / reboot-before-logon & unattended access | Designed but not implemented | Requires low-privilege `PocketDeskNet` service + `%ProgramData%\PocketDesk\` migration. |
| Internet connectivity, NAT traversal & encrypted relay | Designed but not implemented | Long-term product requirement; no relay/E2E transport exists on `main`. |
| Windows Authenticode signing | Blocked or deferred | Requires code-signing certificate. |
| PC-to-phone file transfer (`files.download`) | Designed but not implemented | Reserved permission name only; not implemented. |

## Out of scope (non-goals)

iOS client, browser client, gamepad emulation, unnecessary cloud accounts,
AI features.

*(Long-term intentional requirements — NOT permanently deferred: internet
connectivity, NAT traversal, encrypted relay fallback, unattended access,
pre-sign-in lock/sign-in/UAC control.)*
