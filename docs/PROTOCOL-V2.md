# PocketDesk wire protocol — v2 (LAN device keys, sessions and permissions)

Status: **implemented for the LAN profile.** `docs/PROTOCOL.md` (v1) remains
the source of truth for v1 and is frozen for breaking changes. v1 and v2 share
the same LAN TLS listener; v1 messages keep their v1 shape.

## 1. Goals and compatibility

- Keep v1 messages, binary frames and close codes unchanged.
- Add device identity (device key pair), server host identity, session grants
  and least-privilege per-device permissions on the LAN.
- Version negotiation: v1 handshake stays `v = 1`; v2 uses `v = 2` in a new
  handshake (`challenge` / `hello_v2`). A server accepts both on the LAN.
- No silent downgrade: a client that holds a v2 device key never falls back to
  v1 or legacy-token auth (§3.3). Legacy bearer tokens remain valid on the
  LAN for old records and the `/pair` fallback.
- The browser client and its pairing flow are not part of v1; the Flutter app
  is the only client.

## 2. Transport and framing

LAN only: one TLS listener (default port 8765), private/loopback source
addresses only (`SECURITY.md` §6). No relay, no internet profile.

- Text frames: UTF-8 JSON, one message per frame, ≤ 64 KiB (close **4409**).
- Binary frames: `0x01` screen frame (≤ 512 KiB JPEG), `0x02` file chunk
  (17-byte header + ≤ 65,536 B payload), `0x03` system-audio Opus packet
  (5-byte header + ≤ 4,096 B packet, server → client); 1 MiB transport guard
  (close **1009**).
  Credit-mode clients may use chunks up to 256 KiB and wait for `file_credit`
  before each send; legacy clients keep the 65,536 B chunk behaviour.
- Keepalive: `ping`/`pong` every 5 s; `n` is the client epoch-millisecond
  timestamp; 15 s of no traffic → close **4000**. The client also treats 15 s
  without a pong as a dead link and reconnects.
- Unknown text `t` → `error: unknown_type`, keep the socket open.
- Unknown binary type → `error: bad_message`, keep the socket open.

## 3. Identity and handshake

### 3.1 Keys and ids

- **Server identity key:** long-lived Ed25519 key pair stored on the PC in
  `server_identity.key` (owner-only). Its SHA-256 fingerprint over the raw
  public key is the host identity pinned by the app in addition to the TLS
  certificate fingerprint. The phone obtains the fingerprint out of band from
  the pairing QR or the manual pairing screen and verifies the server identity
  fingerprint against its pin after `hello_ok`.
- **Device key:** Ed25519 key pair generated on the phone at first pairing.
  The private key stays in secure storage and never leaves the phone; the
  public key is sent during pairing.
- **Device id:** 128-bit random value assigned by the PC and bound to the
  device public key. Ids are not secrets.
- **Nonce:** random bytes from the PC, single-use, short TTL.
- Signatures use Ed25519 (algorithm announced as `ed25519` in `pair_request`).

### 3.2 Handshake sequence (`v = 2`)

1. Client connects over TLS with certificate pinning and opens `/ws`.
2. Server sends a challenge immediately after the socket opens:
   ```json
   {"t":"challenge","v":2,"nonce":"<base64url or hex string>","server":"MY-PC","os":"windows","identity":"<server identity fingerprint>","methods":["device_key","legacy_token"]}
   ```
   The server sends nothing else before authentication.
3. Client replies within 5 s with `hello_v2`:
   ```json
   {"t":"hello_v2","v":2,"device_id":"<id>","nonce":"<same nonce>","signature":"<base64url>","timestamp":1767225600,"resume_session":"<optional session id>"}
   ```
   `signature` is the Ed25519 signature by the device private key over the
   UTF-8 string `<device_id>:<nonce>:<server identity fingerprint>`.
   - Legacy v1 token auth through `hello_v2` (LAN only):
   ```json
   {"t":"hello_v2","v":2,"device_id":"","nonce":"<nonce>","signature":"","token":"<v1 token>"}
   ```
     On success the session gets the least-privilege v2 permission set
     (§4.2: `input.pointer`, `input.keyboard`, `input.media`, `screen.view`,
     `files.upload`; no `input.system`). A legacy token for a record that has
     a device public key is rejected with `error: forbidden`, close **4403**
     (no downgrade). Legacy clients that send the v1 `hello` still use the v1
     handshake on LAN and keep v1 behaviour.
4. Server verifies the device record, signature, nonce freshness and revocation
   state. On failure: `error: auth_failed` + close **4401** (auth),
   `error: forbidden` + close **4403**, or `error: clock_skew` + close **4407**
   when the optional timestamp is outside 300 s. On success:
   ```json
   {"t":"hello_ok","v":2,"server":"MY-PC","os":"windows","caps":["mouse","keyboard","screen","media","files","system"],"server_key":"<base64url>","fingerprint":"<server identity fingerprint>","permissions":["input.pointer","input.keyboard","input.media","screen.view","files.upload"]}
   ```
   `caps` remains the server's usable capabilities (`audio` is added only when
   the Windows WASAPI/Opus backend is available); `permissions` is the
   subset granted to this device. The phone closes **4426** if `fingerprint`
   does not match its pinned server identity fingerprint.
- `v` mismatch → `error: unsupported`, close **4402**.
- Missing handshake for 5 s → close **4401**.
- A second handshake on the same socket → `error: bad_message`.

### 3.3 Downgrade prevention

- A v2 client that has a device key requires `v = 2` and `device_key` in the
  challenge. If the challenge has a lower `v`, lacks `device_key` or offers
  only legacy methods, the client closes **4402** and does not retry with v1
  or a token.
- LAN v1 fallback is allowed only for a device record with no device key (an
  old install with a legacy token) after the user is told v2 is unavailable.
  A stored v2 device key never uses this path.
- TLS 1.2 minimum, prefer 1.3. A server identity pin change closes **4426**.
  No plaintext fallback exists.
- The protocol version is fixed for the connection after handshake. A second
  handshake, or a message that tries to change version or auth mode, gets
  `error: bad_message` and is not processed.

## 4. Sessions and permissions

### 4.1 Session

A session is created only after successful handshake. One connection has one
session. The server tracks the session id, device id, permission set,
controller role and idle timer (the session object is server-side; `hello_ok`
carries `permissions`).

- `controller: true` means this session owns input when the single-controller
  rule is enabled. A session without controller may still receive screen
  frames (if `screen.view` is granted) but input messages are rejected with
  `error: controller_busy`.
- `idle_timeout_s` closes an authenticated v2 session after no accepted user
  activity; the default is 900 s and the exact activity list is in §4.1.1.
  Heartbeats keep the socket alive but do not extend the idle timer. On idle
  expiry the server closes **4000** and releases held input. Reconnect needs a
  fresh `hello_v2`; the app does this automatically without re-pairing.
- Reconnect with `resume_session` is allowed only within a short grace window
  (120 s) after an unclean drop and only for the same device id. The old
  session is closed; held input is released. The idle timer starts fresh at
  the new `hello_ok`.
- `timestamp`, when sent, must be within 300 s of server time. On a clock
  skew the server sends `error: clock_skew` and closes **4407**; the client
  keeps its paired credentials (a clock error never unpairs the phone).

### 4.1.1 Idle activity list

For a v2 session the idle timer starts at `hello_ok`. It resets only when the
server accepts a client-to-server message in the left column (after
authentication, permission and controller checks).

| Resets idle timer | Does not reset idle timer |
|---|---|
| `move`, `click`, `down`, `up`, `scroll`, `zoom`, `tap_abs`, `pointer_abs` | `ping`, `pong` |
| `text`, `key`, `key_batch`, `hotkey` | `screen_ack` (automatic flow control) |
| `audio_start`, `audio_stop` | `audio_started`, `audio_stopped` (server replies/pushes) |
| `media`, `present`, `system` | `file_progress`, `file_credit`, `file_ok` (server replies) |
| `clipboard_set`, `clipboard_get` | `clipboard_ok`, `clipboard_data`, `clipboard_changed` (server replies/pushes), `clipboard_watch` (foreground lifecycle) |
| `screen_start`, `screen_update`, `screen_stop` | `hello_ok`, `caps`, `permissions`, `screen_info` and screen frames (server pushes) |
| `file_begin`, each accepted `0x02` chunk, `file_end`, `file_cancel` | Rejected messages (`error`), rate-limited or forbidden messages, unknown types |
| `control_request` | Pairing messages sent before a session exists |

### 4.2 Permission names

| Permission | Feature |
|---|---|
| `input.pointer` | `move`, `click`, `down`, `up`, `scroll`, `zoom`, `tap_abs`, `pointer_abs` |
| `input.keyboard` | `text`, `key`, `key_batch`, `hotkey` |
| `input.media` | `media`, `present` |
| `input.system` | `system` (and only when the server `system` cap is present) |
| `clipboard.text` | `clipboard_set`, `clipboard_get`, `clipboard_watch`, `clipboard_changed` (and only when the server `clipboard` cap is present; not auto-granted to pre-v1.1 records) |
| `screen.view` | `screen_start`, `screen_update`, `screen_ack`, screen frames |
| `files.upload` | `file_begin`, `file_credit_request`, server `file_credit`, `file_end`, `file_cancel`, `0x02` chunks |
| `audio.listen` | `audio_start`, `audio_stop`, `audio_started`, `audio_stopped`, `0x03` system-audio packets (only when the `audio` cap is present; new key-paired devices get it by default, existing records and legacy tokens do not) |

`files.download` (PC → phone) is reserved and not implemented.

Server push message:
```json
{"t":"permissions","permissions":["input.pointer","input.keyboard","screen.view","files.upload"],"session":"<session id>"}
```
Sent at handshake and whenever the PC changes the device's permissions.
Removing a permission takes effect immediately: the next message for that
feature gets `error: forbidden`; an active screen stream, file transfer or
system-audio stream for that feature is stopped (audio sends `audio_stopped`
with `reason: "permission"`) and a partial file is deleted. Removing any input
permission releases held buttons and keys. `input.system` is checked only for
v2 sessions; v1 keeps the server capability rule.

### 4.2.1 File backpressure and quotas

A client adds `"credit":true` to `file_begin` to request credit-based flow
control. The server replies:
```json
{"t":"file_credit","id":"u1","bytes":262144}
```
`bytes` is a positive allowance of unsent file bytes for that transfer. The
client sends no more than its remaining allowance and waits for more credit.
Each accepted chunk consumes allowance. When the allowance reaches zero, the
client sends `{"t":"file_credit_request","id":"u1"}`. The server grants the
next window only after that request. Credit mode permits chunks up to 256 KiB.
Legacy clients omit `credit` and keep the existing 65,536-byte chunk behavior.

The PC enforces `max_concurrent_transfers` across all sessions,
`per_device_quota_bytes` per device, `total_quota_bytes` for `Received/`, and
`free_disk_floor_bytes` on the destination drive. It rejects an upload that
exceeds these limits at `file_begin` with `too_large`. Existing files count
toward quotas. PC → phone transfer and resume remain out of scope.

An active upload that has no accepted chunk or granted credit request for
`file_transfer_idle_timeout_s` (default 300 s, minimum 1 s, cannot be
disabled) is abandoned. The server closes its file handle, deletes the
`.part` file, and releases its quota reservations, even when the device
session stays active. Later messages for that transfer `id` get
`bad_message` (`unknown transfer id`). The timeout is checked when transfer
messages arrive and by a periodic server sweep.

### 4.3 Control handoff

```json
{"t":"control_request"}
```
Server replies with one of:
```json
{"t":"control_granted","session":"s_..."}
{"t":"control_denied","code":"controller_busy","holder":"<device name>"}
```
When the holder disconnects, is revoked, or releases control, the server sends
`control_granted` to a waiting session if policy allows. The single-controller
rule is behind the `single_controller` setting (default off for LAN v1
compatibility); v1 sessions keep the v1 multi-client rule.

## 5. Pairing and trust

### 5.1 Attended LAN pairing

The PC displays a one-time 6-digit code. The existing QR / `POST /pair`
remains valid for v1 clients. For v2 the client sends over the WebSocket:

```json
{"t":"pair_request","code":"123456","device":"Pixel 8","device_key":"<base64url public key>","alg":"ed25519"}
```
Server response:
```json
{"t":"pair_ok","device_id":"d_...","server_identity":"<fingerprint>","trust":"trusted_attended","permissions":[...]}
```
Errors: `auth_failed`, `rate_limited`, `not_available` (paused), `bad_message`,
`pairing_denied`.

Pairing approval: a valid code is consumed first, then the PC must explicitly
**Allow** the new v2 pairing (the same applies to `POST /pair` when
`public_key` is present). The phone waits while the PC shows Allow/Deny (and a
notification); no response within 30 s is a denial (`pairing_denied`), and a
denied/timed-out request never creates a device record. The code stays
single-use either way.

Code rules:

- Exactly 6 ASCII digits from `secrets.randbelow(10**6)`. The PC's QR carries
  the v1 process-wide code; `pair_request` accepts and consumes that QR code
  once on LAN under the same TTL, attempt and single-use rules. Each active
  tray flow gets its own code; concurrent flows do not invalidate each other.
- TTL: default 120 s and hard maximum 120 s. An expired code fails with
  `auth_failed`.
- Single use: the first successful request consumes the code atomically; a
  used or expired code never works again.
- Attempts: 5 wrong attempts burn the code.
- Layered rate limits: per-source request bucket, per-source lockout (5
  failures in 5 minutes → 5-minute lockout, `rate_limited`), and the per-PC
  global bucket (20 pairing requests per minute, counting only requests that
  passed the per-source layer). Repeated requests after lockout close the
  socket with **4413**.
- Codes travel only inside the end-to-end TLS session and are never written to
  logs, errors or audit events.

The tray action **Show pairing code** creates a flow and shows the code until
it expires or is used; the code is never logged. On success the PC records a
key-only device record (`trusted_attended`) with the least-privilege set plus
`audio.listen`; `pair_request` never creates an `attended_only` or unattended
device. Existing device records keep their stored permissions and are **not**
auto-upgraded with `audio.listen`; legacy bearer-token records never receive
it automatically.

LAN client compatibility (Flutter): a code from the PC QR code is first sent
to `POST /pair` with the optional `public_key` field. The current server keeps
the v1 response fields and also returns `device_id`, `server_key`, `fingerprint`
(the server identity fingerprint); when `device_id` and `fingerprint` are
present the client discards the returned bearer token and connects with
`hello_v2` using its device key. An old v1 server omits those fields, so the
client keeps the token and uses v1 `hello`. A code from the manual tab is
first sent as v2 `pair_request` (it may be a per-flow tray code); the client
falls back to `POST /pair` only when the PC does not speak v2 (`no_challenge`,
`closed`, `unsupported`, `unknown_type`). Wrong codes (`auth_failed`), rate
limits and timeouts never retry on the other endpoint, so pairing attempts are
not double-counted. `pair_request` waits at most 3 s for `challenge` before
treating the PC as v1. Wrong codes count for every active pair flow, so
concurrent flows burn after 5 wrong attempts.

### 5.2 Trust and permission admin (PC-local only)

These actions are tray UI actions, not network messages. Permission changes
are pushed to live sessions as `permissions` (§4.2). Revocation removes the
device record and public key, closes live sessions with **4401**, and has no
network request/ack from the phone.

Server behaviour: the PC tray **Devices** submenu shows each device with its
name, last seen time and per-device permission toggles, plus **Disconnect**
and **Revoke**; **Revoke all** clears the store. A live session closes
**4401** in under 2 s on revoke. Local audit events (JSON lines in
`audit.log`) record pairing, permission changes, revoke/revoke-all, session
start/end and file saved. Codes, tokens, keys and typed text are never written
to the audit log.

## 6. Feature messages

All v1 feature messages keep their v1 shape and rules unless listed here.

### 6.1 Screen streaming

- `screen_start`, `screen_update`, `screen_stop`, `screen_ack`, `screen_info`
  and binary `0x01` JPEG frames keep the v1 shape and limits (512 KiB JPEG
  cap, backpressure, adaptive quality, idle-frame skip, pointer release on
  stop/monitor change/disconnect).
- For v2 sessions the server checks the `screen.view` permission before
  dispatch.

### 6.2 File transfer

- Keep `file_begin` / `0x02` / `file_end` / `file_ok` / `file_progress` /
  `file_cancel`, sanitizer and SHA-256 rules from v1.
- Flow control and quotas use the contract in §4.2.1: `file_begin` may set
  `"credit":true`; the server replies `file_credit`; later windows require a
  client `file_credit_request`. Legacy clients retain the v1 chunk behavior.
- Abandoned uploads expire after `file_transfer_idle_timeout_s` (§4.2.1).
- Progress cadence remains ≤ 1 message per 500 ms per transfer.

### 6.3 Input and system

- Unchanged message shapes and validation.
- Additive `key_batch` (advertised by the `key_batch` cap) types 1–64
  allowlisted key presses in order as one `text`-bucket message; clients use
  it only when the cap is present and keep their own pacing under the limits.
- For v2 sessions the server checks the session permission and controller role
  before dispatch (§4).
- `system` still requires both the `input.system` permission and the server
  `system` capability for v2; v1 keeps the server-capability rule.

### 6.4 System audio streaming (additive, Windows)

- Only available when the server advertises the `audio` cap (Windows WASAPI
  loopback of the default playback device + Opus encoder). No microphone
  device is ever opened.
- Client messages:
  ```json
  {"t":"audio_start"}
  {"t":"audio_stop"}
  ```
  `audio_start` requires `audio.listen`; `audio_stop` is always accepted for
  the same session and is not rate-limited.
- Server replies:
  ```json
  {"t":"audio_started","codec":"opus","sample_rate":48000,"channels":2,"frame_ms":20}
  {"t":"audio_stopped","reason":"stopped|permission|paused|error"}
  ```
  `audio_stopped` is sent on server-initiated stops (permission removal,
  pause/panic, capture error); a client-requested `audio_stop` needs no ack.
  One stream is active per PC; a second session's `audio_start` gets
  `error: not_available`.
- Binary `0x03` frames:
  ```
  byte 0      : 0x03
  bytes 1-4   : uint32 big-endian Opus packet sequence (starts at 1)
  bytes 5..   : raw Opus packet (20 ms, ≤ 4,096 bytes)
  ```
- Bounded buffers: the server keeps at most 3 queued frames (~60 ms) and
  drops the oldest when full; the phone decoder queue is similarly bounded
  and drops old packets to stay close to live (< 200 ms target). Input/screen
  handling is never blocked by audio capture or sends.
- The stream is off by default and stops on `audio_stop`, disconnect, revoke,
  losing `audio.listen`, server pause, panic/Stop all and server stop.

## 7. Error codes

Existing v1 codes remain: `auth_failed`, `unknown_type`, `bad_message`,
`bad_key`, `rate_limited`, `forbidden`, `unsupported`, `not_available`,
`internal`, `too_large`, `duplicate_id`, `checksum_mismatch`, `cancelled`.

v2 adds:

| Code | Meaning |
|---|---|
| `controller_busy` | Another v2 session owns input (single-controller mode) |
| `clock_skew` | `hello_v2` timestamp is more than 300 s from server time; credentials stay paired |
| `pairing_denied` | PC user denied a v2 pairing request (or approval timed out) |

Error `id` is included for `file_*` failures as in v1. Never put tokens, codes
or typed text in `msg`.

## 8. Close codes

v1 codes stay: 1000, 4000, 4001, 4002, 4009, 4013 (existing values: 4000 idle,
4401 auth, 4402 version, 4409 frame size, 4413 rate limit abuse).

Add:

| Code | Meaning |
|---|---|
| 4403 | Forbidden: a legacy token was used for a device that requires its device key, or the device lacks permission at handshake |
| 4407 | Clock skew: `hello_v2` timestamp outside 300 s (not an auth/revocation failure; keep credentials) |
| 4426 | Client-side: server identity key changed unexpectedly; re-pair required |

## 9. Versioning and compatibility

- v1 and v2 coexist on the LAN. The server accepts the v1 `hello` and the v2
  `hello_v2`. Clients prefer v2 when available.
- A v2 client with a device key never falls back to v1 or legacy auth. LAN
  fallback exists only for legacy-token records without a device key (§3.3).
- Additive optional fields and new message types keep the same major version
  as in v1 §9. Breaking changes bump the major version.
- A v2-only message sent to a v1 server gets `unknown_type`; clients must
  degrade gracefully and keep the socket open.
- Update this file before both server and client code, and add test vectors
  for signatures and nonce rejection before shipping v2.

## 10. Signature test vectors

The signing input is the UTF-8 string:

```
<device_id>:<nonce>:<server identity fingerprint>
```

Example (not a real key):

```
d_7f3a9c01:example-nonce:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
```

The device signs this exact string with its Ed25519 private key. The server
recomputes the same string using the pinned server fingerprint and verifies
the signature. A mismatch, a reused nonce, a revoked device key or a wrong
server fingerprint fails with `auth_failed` and close **4401**.
