# Wire Protocol — v1

> v1 is the current LAN protocol and stays additive-only. The v2 LAN
> handshake (device keys, sessions, permissions) is in
> [`PROTOCOL-V2.md`](PROTOCOL-V2.md).

**Source of truth.** The server (`server/src/pocketdesk/protocol/messages.py`, `codec.py`) and every client must match this file exactly.

> v1 has not been released. Corrections made before Milestone 1 is ticked are editorial and keep `v = 1`. After release, follow §9 Versioning.

## 1. Transport

- **Single TLS port**, default **8765**, served by `aiohttp`:
  | Method | Path | Purpose |
  |---|---|---|
  | `GET` | `/` | Minimal notice (the Android app is required; no web client) |
  | `POST` | `/pair` | Pairing (one-time code → token / v2 pairing result) |
  | `GET` | `/ws` | WebSocket upgrade (WSS) |
- Plain HTTP is never served. TLS is mandatory for all three endpoints.
- WebSocket URL: `wss://<host>:8765/ws`.
- **Text frames:** UTF‑8 JSON, exactly one message per frame, **≤ 64 KiB**. Larger → close `4409`.
- **Binary frames:** registered types below.
  - `0x01` screen frames: 9-byte header + JPEG payload, **≤ 512 KiB** JPEG (the server lowers quality to fit).
  - `0x02` file chunks: 17-byte header + payload **≤ 65,536 B** for legacy clients; optional credit mode permits up to 256 KiB. Larger → close `4409`.
  - `0x03` system-audio frames: 5-byte header + raw Opus packet **≤ 4,096 B**, server → client (§6.3).

  | Type byte | Direction | Meaning |
  |---|---|---|
  | `0x01` | server → client | JPEG screen frame (§6.1) |
  | `0x02` | client → server | File chunk (§6.2) |
  | `0x03` | server → client | Opus system-audio packet (§6.3) |

  Unknown binary type → `error: bad_message`; ignore the frame, keep the socket open.
- **Transport guard:** frames above 1 MiB are closed by the transport with `1009` before application parsing to bound memory per connection.
- Every JSON message has `"t"` (type). Unknown `"t"` → `error: unknown_type`; **do not disconnect**.
- `protocol_version = 1`, carried as `"v"` in `hello` and `hello_ok`.

## 2. Pairing (HTTP, not WS)

### QR payload
```
https://<ip>:<port>/?code=<6-digit-code>&fp=<64-hex-fingerprint>
```
- `<ip>` is a private LAN address from the served interface list.
- `<fp>` is the **full lowercase SHA‑256 hex** (64 chars) of the DER certificate, no colons.
- The Flutter app reads `code` and `fp` from the QR payload (or manual entry)
  and pairs using `POST /pair` or the v2 `pair_request`. `POST /pair` is one of
  the endpoints that consumes a code; on LAN the v2 `pair_request` also accepts
  the QR code once (`PROTOCOL-V2.md` §5.1).
- A client that scans the QR and does not complete pairing within the code's lifetime must re-show the QR.

### `POST /pair`
Request body (JSON):
```json
{"code": "123456", "device": "Pixel 8", "public_key": "<optional device public key>"}
```
- `code`: exactly 6 ASCII digits.
- `device`: 1–64 characters after trimming; used for display and logs.
- `public_key` (optional, added for v2): the device's Ed25519 public key; when
  present the device record is bound to that key.

Response `200`:
```json
{"token": "<opaque url-safe string>", "device_id": "<id>", "server_key": "<b64>", "fingerprint": "<server identity sha256>"}
```
- Token = `secrets.token_urlsafe(32)`: **256 bits of entropy**, 43 URL-safe characters.
- The server stores **only** `sha256(token)` as lowercase hex, plus device name, created and last-seen timestamps. The plaintext token is never persisted or logged.
- `token` and `device_id`/`server_key`/`fingerprint` are additive v2 fields on
  the same response: a v2 app discards the token when `device_id` and
  `fingerprint` are present and connects with `hello_v2`; an old v1 server
  returns only `token`.

### Code lifecycle
- One-time, **120 s** expiry, exactly 6 digits, generated with `secrets.randbelow(10**6)`.
- **5 failed attempts per code** → that code is burned.
- **5 failed attempts from one source IP within 5 minutes** → that IP is locked out for 5 minutes.
- **Global rate limit** on `/pair`: 20 requests/minute across all sources (configurable).
- These counters are independent: burning a code does not lock the IP, and an IP lockout does not burn unrelated codes.

### HTTP errors
HTTP errors use the same envelope as WS errors:
```json
{"t": "error", "code": "<code>", "msg": "<human readable>"}
```
| Status | `code` | Meaning |
|---|---|---|
| 400 | `bad_message` | Malformed JSON, wrong field types, invalid device name |
| 401 | `auth_failed` | Wrong, expired, already-used code, or bad `code` length |
| 403 | `pairing_denied` | v2 device-key pairing was denied on the PC (or approval timed out) |
| 429 | `rate_limited` | IP lockout or global rate limit exceeded |
| 500 | `internal` | Unexpected server error |
| 503 | `not_available` | Server is paused (panic or tray pause) |

## 3. Handshake, keepalive, close

### Handshake
Client → server, **first message, within 5 s of connect**:
```json
{"t": "hello", "v": 1, "token": "<device-token>", "device": "Pixel 8"}
```
Server → client:
```json
{"t": "hello_ok", "v": 1, "server": "MY-PC", "os": "windows", "caps": ["mouse", "keyboard", "screen", "media", "files", "system"]}
```
- `os` ∈ `windows | macos | linux`.
- `caps` reflects **what is actually usable right now**: omit `screen` when capture is unavailable, `clipboard` when no clipboard backend is available, `audio` when Windows WASAPI loopback/Opus is unavailable, and `system` unless `allow_system_actions` is enabled on the PC. `mouse`, `keyboard`, `key_batch`, `media`, `files` are always present when the server is healthy.
- The server may push `{"t":"caps","caps":[...]}` when the usable feature set changes while connected (for example after enabling system actions in the tray). Clients must update their UI from it. This message is additive to v1.
- `device`: 1–64 characters after trimming. It is used for display and logging; the authoritative stored name is the one from `/pair`. A mismatch is not an auth failure.
- Before a valid `hello`, the server sends **nothing** to the socket and processes no other message.
- Failure: `{"t":"error","code":"auth_failed","msg":"..."}` then close **4401**.
- Missing `hello` for 5 s → close **4401** (no error frame required).
- `v` mismatch → `error: unsupported`, close **4402**.

### Keepalive and RTT
- Every 5 s: `{"t":"ping","n":<int>}` → `{"t":"pong","n":<int>}`.
- `n` is the **client clock at send time in epoch milliseconds**. The server echoes it unchanged so the client can compute `RTT = now_ms - n`. It is not an arbitrary sequence number.
- No message of any kind for **15 s** → close **4000** (idle).
- Ping/pong while screen streaming or a file transfer is in progress still counts as traffic; the socket must be kept alive by the client in all states.

### Close codes
| Code | Reason |
|---|---|
| 1000 | Normal / user disconnected |
| 4000 | Idle timeout (15 s no traffic) |
| 4401 | Auth failed or no `hello` within 5 s |
| 4402 | Unsupported protocol version |
| 4409 | Frame too large (text > 64 KiB, legacy `0x02` chunk > 65,536 B, credit chunk > 256 KiB, `0x01` JPEG > 512 KiB) |
| 4413 | Rate limit violation after repeated abuse |

## 4. Text message catalogue

All fields are required unless marked *optional*. Numbers are integers unless stated.

### 4.1 Mouse
| `t` | Fields | Rules |
|---|---|---|
| `move` | `dx`, `dy` (−32768…32767) | Relative pixels. Client applies pointer sensitivity and natural-scroll settings before sending; server does not scale. Coalesced at ~8 ms ticks. |
| `click` | `b` ∈ `left|right|middle`, `n` ∈ `1|2` *optional* (default 1) | `n=2` = double click. |
| `down` / `up` | `b` ∈ `left|right|middle` | Drag; must be paired on the same connection. |
| `scroll` | `dx`, `dy` (−32768…32767) | `dy > 0` = wheel **up**, `dy < 0` = wheel down. Natural/inverted scrolling is applied client-side. |
| `zoom` | `d` (−10…10, ≠ 0) | Pinch → `Ctrl` held + wheel `|d|` steps; `d > 0` = zoom in (wheel up). |
| `tap_abs` | `x`, `y` (float 0.0–1.0), `b` ∈ `left|right|middle` *optional* (default `left`) | Only while streaming; coordinates are normalized inside the streamed monitor rect from `screen_info`. Server maps to absolute desktop coordinates. Long-press → right click is a client-side decision. |
| `pointer_abs` | `a` ∈ `down|move|up`, `x`, `y` (float 0.0–1.0), `b` ∈ `left|right|middle` *optional* on `move`/`up` | Only while streaming (`forbidden` otherwise); same normalized coordinates as `tap_abs`. `b` is required on `down`. The server tracks the pressed button per connection: `move`/`up` without a preceding `down`, or a second `down` while a button is held → `bad_message`. The server releases the held button on `up`, `screen_stop`, monitor change (`screen_update.monitor` or `screen_start`), or disconnect. Counts in the pointer rate bucket. |

### 4.2 Keyboard
| `t` | Fields | Rules |
|---|---|---|
| `text` | `s` (string, 1–256 **characters**, Unicode) | Types literal text. `\n` → Enter, `\t` → Tab; other control characters → `bad_message`. Injection uses a platform Unicode mechanism (§7), never key-name translation. |
| `key` | `k` (allowlist, lowercase exact), `a` ∈ `press|down|up` | Single key action. |
| `key_batch` | `keys` (array of 1–64 allowlisted names) | Additive; advertised by the `key_batch` cap. Types each key as a press in array order (a batch carries presses only; held keys use `key` down/up). |
| `hotkey` | `keys` (array of 2–4 allowlisted names) | Press in array order, release in reverse. Must include ≥ 1 modifier and ≤ 1 non-modifier. |

**Allowed key names** (exact, lowercase): `a`–`z`, `0`–`9`, `f1`–`f24`, `enter`, `esc`, `tab`, `space`, `backspace`, `delete`, `home`, `end`, `pageup`, `pagedown`, `up`, `down`, `left`, `right`, `shift`, `ctrl`, `alt`, `win`, `cmd`, `capslock`, `insert`, `printscreen`.

Anything else → `error: bad_key`. `cmd` maps to ⌘ on macOS and to `win` on Windows/Linux; `win` is ignored on macOS. Ctrl+Alt+Del is OS-restricted and intentionally unsupported.

### 4.3 Media, presentation, system
```json
{"t":"media","a":"playpause|next|prev|volup|voldown|mute"}
{"t":"present","a":"next|prev|start|end|blank"}
{"t":"system","a":"lock|sleep"}
```
- `present` mapping: `next` → `pagedown`, `prev` → `pageup`, `start` → `f5`, `end` → `esc`, `blank` → `b`.
- `system` is accepted **only** when the `system` cap is present and `allow_system_actions = true` on the PC; otherwise `error: forbidden`. `lock` and `sleep` use the OS APIs described in §7.

### 4.4 Screen streaming
Client → server:
```json
{"t":"screen_start","fps":15,"quality":60,"scale":0.5,"monitor":1}
{"t":"screen_update","fps":10,"quality":40,"scale":0.4}
{"t":"screen_stop"}
{"t":"screen_ack","seq":12345}
```
- `screen_start` fields are all *optional* with defaults: `fps` 1–30 (default 15), `quality` 10–100 (default 60), `scale` 0.1–1.0 (default 0.5), `monitor` ≥ 1 (default 1). Out-of-range field values or a `monitor` above the available count → `bad_message`.
- `screen_update`: any subset of the same fields; omitted fields keep their current value. `monitor` change re-emits `screen_info`. A `screen_update` with an unavailable `monitor` → `bad_message` and leaves the current stream unchanged.
- `screen_ack.seq`: last received frame sequence from `0x01` header.

Server → client after start and after any monitor change:
```json
{"t":"screen_info","w":1920,"h":1080,"sw":960,"sh":540,"mx":0,"my":0,"mw":1920,"mh":1080,"monitors":1}
```
- `w,h`: full desktop size; `sw,sh`: encoded/scaled frame size, computed as `round(mw*scale)` × `round(mh*scale)` from the selected monitor rect.
- `mx,my,mw,mh`: rectangle of the streamed monitor inside the desktop, used for `tap_abs`.
- `monitors`: number of monitors available.
- `tap_abs` while not streaming → `error: forbidden`.

Backpressure and adaptation:
- Skip (never queue) a frame if the socket send buffer is full (above the transport high-water mark).
- `lag = last_sent_seq - last_acked_seq`. If `lag > 3`, reduce effective quality by 10 (floor 10) and cap effective fps at 10.
- If `lag ≤ 1` continuously for 3 s, raise effective quality by 5 (ceiling requested quality) and restore requested fps.
- `screen_update` resets the adaptation target to the newly requested values.

### 4.5 File transfer (phone → PC)
```json
{"t":"file_begin","id":"u1","name":"photo.jpg","size":1234567}
{"t":"file_credit_request","id":"u1"}
{"t":"file_credit","id":"u1","bytes":262144}
{"t":"file_end","id":"u1","sha256":"<64 lowercase hex>"}
{"t":"file_ok","id":"u1","size":1234567}
{"t":"file_progress","id":"u1","bytes":524288}
```
- `id`: 1–16 chars from `[A-Za-z0-9_-]`. It occupies the 16-byte binary header (§6.2), NUL-padded.
- `name`: 1–1024 characters; the sanitized final filename must be ≤ 255 bytes of UTF‑8 (`SECURITY.md` §8). `size`: 0…`max_file_size_bytes` (default 2 GiB); exceeding it is rejected at `file_begin` with `too_large`.
- One active transfer per `id`; a duplicate active `id` → `duplicate_id`.
- After `file_begin`, send zero or more `0x02` binary frames (zero for `size = 0`), then `file_end`. Legacy chunk payload ≤ 65,536 B; credit mode permits up to 256 KiB; a larger frame → close **4409** (§1).
- `file_progress.bytes` is **cumulative bytes received so far** for that `id` (not a delta). Sent by the server at most every 500 ms per transfer.
- R10 credit flow control is optional and additive. A client sends `file_begin` with `"credit":true` to request bounded backpressure. The server replies `file_credit` with the same transfer `id` and a positive `bytes` allowance. The client may send up to that many unsent bytes, then waits for the next credit. Each accepted chunk consumes credit. `file_credit` is a server reply and does not reset the idle timer. A credit-mode transfer must not send a chunk above its remaining allowance; the server rejects it with `forbidden` and leaves the transfer active. After the allowance reaches zero, the client sends `{"t":"file_credit_request","id":"u1"}`. The server grants the next window only after receiving that request. A chunk above the remaining allowance is rejected with `forbidden` and leaves the transfer active, so a sender cannot bypass backpressure. Credit mode permits chunks up to 256 KiB; the default credit window is 256 KiB. Legacy clients omit `credit`; they retain the existing 65,536-byte chunks and frame limit without credit messages.
- Server verifies SHA‑256 on `file_end`. Mismatch → `checksum_mismatch`, partial file deleted.
- Success → server replies `{"t":"file_ok","id":"u1","size":1234567}`; failure → `error` with the applicable code.
- `{"t":"file_cancel","id":"u1"}` aborts a transfer; the server deletes the partial file, replies `error: cancelled`, and sends no completion notification. Same cleanup on disconnect.
- Multiple concurrent transfers are allowed, up to `max_concurrent_transfers` (default 2), across the PC rather than separately per connection. `per_device_quota_bytes` limits each device's active and stored uploads, `total_quota_bytes` limits all uploads in `Received/`, and `free_disk_floor_bytes` reserves free space on the destination drive. Quota and disk-floor failures are rejected at `file_begin` with `too_large`. Existing files count toward quotas; quota changes do not delete files. PC → phone transfer and upload resume remain out of scope.
- An active upload with no accepted chunk or granted credit request for `file_transfer_idle_timeout_s` (default 300 s, minimum 1 s) is abandoned. The server closes its file handle, deletes the `.part` file, and releases its quota reservation. Later messages for that transfer `id` get `bad_message` (`unknown transfer id`). The timeout is checked on incoming file messages and by a periodic sweep.

### 4.6 Clipboard text (v1.1 additive; manual + opt-in foreground sync)
```json
{"t":"clipboard_set","s":"Hello, World! ñ 😀"}
{"t":"clipboard_ok"}
{"t":"clipboard_get"}
{"t":"clipboard_data","s":"Hello, World! ñ 😀","truncated":false}
{"t":"clipboard_watch","enabled":true}
{"t":"clipboard_changed","s":"Hello, World! ñ 😀","truncated":false}
```
- **Manual actions:** `clipboard_set` and `clipboard_get` run on explicit user action (e.g. **Paste on PC** waits for `clipboard_ok` before sending `hotkey(["ctrl","v"])`; **Copy from PC** copies `clipboard_data` to the phone).
- **Opt-in foreground auto sync:** off by default. Clients send `clipboard_watch` (`enabled: true`) only while opted in and in the foreground, and `enabled: false` when leaving the foreground or disabling the toggle. Server resets `watch` to `false` on disconnect.
- `clipboard_changed` is pushed only to sessions with `watch = true`, the `clipboard` capability, and (on v2 sessions) the `clipboard.text` permission — re-checked at send time. Outgoing pushes are throttled (at most 2/s, coalescing bursts to the latest text).
- **Sensitive/excluded skip:** auto sync skips Windows clipboard items marked with `ExcludeClipboardContentFromMonitorProcessing`, `Clipboard Viewer Ignore`, `CanIncludeInClipboardHistory = 0`, or `CanUploadToCloudClipboard = 0`, and skips Android items marked `EXTRA_IS_SENSITIVE` / `android.content.extra.IS_SENSITIVE`.
- **Echo-loop prevention:** both endpoints compare in-memory SHA-256 digests only (never persisted or logged) so writes do not echo back.
- `clipboard_set.s`: Unicode string, 0–16,384 characters and ≤ 49,152 UTF-8 bytes. `\r`, `\n`, and `\t` are allowed; lone surrogates and all other `Cc` control characters are rejected with `bad_message` (without echoing `s`).
- `clipboard_ok`: confirms the PC clipboard was updated.
- `clipboard_get`: requests the current PC clipboard text. Server returns `clipboard_data` with `s` sanitized (control chars other than `\r`, `\n`, `\t` stripped; lone surrogates replaced) and safely truncated to ≤ 16,384 characters and ≤ 49,152 UTF-8 bytes. `truncated` is `true` if the PC clipboard text exceeded either cap and `false` otherwise.
- Requires the `clipboard` capability (`not_available` if no clipboard backend exists) and, on v2 sessions, the `clipboard.text` permission (`forbidden` otherwise).
- Clipboard contents are **never** logged, recorded in the audit log, stored on disk, or echoed in error messages.

### 4.7 System audio streaming (additive; Windows loopback + Opus)
```json
{"t":"audio_start"}
{"t":"audio_stop"}
{"t":"audio_started","codec":"opus","sample_rate":48000,"channels":2,"frame_ms":20}
{"t":"audio_stopped","reason":"stopped|permission|paused|error"}
```
- Requires the `audio` cap (advertised only when the Windows WASAPI loopback/Opus backend is available). No microphone is captured.
- On v2 sessions `audio_start` requires `audio.listen`; v1 legacy tokens do not get it automatically. `audio_stop` is always accepted and is not rate-limited.
- Off by default. One active stream per PC; a second session's `audio_start` gets `not_available`. The server queues at most 3 frames (~60 ms) and drops the oldest when full.
- Server stops capture on `audio_stop`, disconnect, revoke, permission removal, pause, panic/Stop all and server shutdown; server-initiated stops send `audio_stopped` when the socket is still open.
- Binary `0x03` frame format is in §6.3.

## 5. Error messages
```json
{"t":"error","code":"<code>","msg":"<human readable, never a token/code/typed text>","id":"u1"}
```
`id` is optional and is included only for `file_*` failures so the client can match the failed transfer.

Codes: `auth_failed`, `unknown_type`, `bad_message`, `bad_key`, `rate_limited`, `forbidden`, `unsupported`, `not_available`, `internal`, `too_large`, `duplicate_id`, `checksum_mismatch`, `cancelled`.

`not_available` covers a feature the PC cannot provide right now (e.g., screen capture unavailable). Rate-limit errors are sent once per abuse window, then messages are silently dropped to avoid log spam.

## 6. Binary frame formats

### 6.1 `0x01` — screen frame (server → client)
```
byte 0      : 0x01
bytes 1-4   : uint32 big-endian frame sequence (wraps at 2^32)
bytes 5-6   : uint16 big-endian width   (= sw)
bytes 7-8   : uint16 big-endian height  (= sh)
bytes 9..   : JPEG payload
```
Width/height are the **encoded** dimensions, i.e. `screen_info.sw/sh`.

### 6.2 `0x02` — file chunk (client → server)
```
byte 0      : 0x02
bytes 1-16  : 16 ASCII bytes = transfer id, NUL (0x00) padded
bytes 17..  : raw file chunk, ≤ 65,536 bytes
```
The id must already be ≤ 16 ASCII chars; unpadded trailing NULs are stripped by the server.

### 6.3 `0x03` — system audio frame (server → client)
```
byte 0      : 0x03
bytes 1-4   : uint32 big-endian Opus packet sequence (starts at 1)
bytes 5..   : raw Opus packet (20 ms, ≤ 4,096 bytes)
```
The client feeds the packet to its Opus decoder (`48 kHz`, stereo unless
`audio_started` says otherwise) and drops old packets when playback falls
behind.

## 7. Platform behaviour (implementation notes)

v1 ships **Windows only**. The macOS/Linux behaviours below are specified now for the post-v1 milestone; the `os` enum already reserves `macos` and `linux`.

- **Unicode text:** Windows uses `SendInput` with `KEYEVENTF_UNICODE`; macOS/Linux fall back to a temporary clipboard write + Ctrl/Cmd+V, restoring the previous clipboard contents afterwards. Clipboard is never logged.
- **Media keys:** use OS media keys where available (`VK_MEDIA_PLAY_PAUSE`, etc.); otherwise map to `key` events.
- **System:** Windows `LockWorkStation` / `SetSuspendState`; macOS `pmset` / loginwindow lock; Linux `loginctl lock-session` / `systemctl suspend`. Failure → `not_available`.

## 8. Rate limits (per authenticated connection)
| Bucket | Message types | Limit |
|---|---|---|
| pointer | `move`, `click`, `down`, `up`, `scroll`, `zoom`, `tap_abs`, `pointer_abs` | 200 msg/s |
| text | `text`, `key`, `key_batch` | 20 msg/s |
| hotkey | `hotkey` | 10 msg/s |
| clipboard | `clipboard_set`, `clipboard_get`, `clipboard_watch` | 10 msg/s |
| screen | `screen_start`, `screen_update`, `screen_stop`, `screen_ack` | 60 msg/s |
| file credit | `file_credit_request` | 1,024 msg/s (one per 256 KiB window) |
| other | `ping`, `audio_start`, `audio_stop`, `file_begin`, `file_end`, remaining text types | 20 msg/s |

Token-bucket, 1 s window. Exceeding a bucket drops the message and emits one `rate_limited` per window; after 3 violations in 10 s close **4413**. `0x02` file chunks are not text messages: legacy chunks use the 65,536 B frame cap; credit chunks use the 256 KiB cap and granted allowance. Transfers also use `max_concurrent_transfers` and the storage quotas. Release messages (`up`, `key` with `a:"up"`, `pointer_abs` with `a:"up"`) are never dropped by rate limits and do not consume a bucket, so a held button or key can always be released. Clients coalesce touchpad `move` deltas to 60–120 messages/s.

## 9. Versioning
- Additive optional fields keep `v = 1`; unknown fields are ignored. Additive message types also keep `v = 1`, but an older peer that does not know the type replies `unknown_type` and stays connected (§1), so senders must degrade gracefully.
- Breaking changes bump `v`; the server rejects mismatched majors with `error: unsupported` and close **4402**.
- Changes to this file must be made **first**, then applied to server and client together.
