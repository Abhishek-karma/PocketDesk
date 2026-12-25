# PocketDesk wire protocol — v2 draft

Status: **R5 and R7 implemented. R10 file backpressure, quotas and
abandoned-upload expiry are implemented; the hosted physical 500 MB relay
acceptance remains open.**
Device keys, server identity keys, `challenge`/`hello_v2`, session grants,
pending approval, replay/expiry handling and the idle-activity list are
implemented. R7 adds `pair_request`/`pair_ok`, per-session approval flows,
the unattended session policy, the PC tray pairing/approval code display and
Devices menu, and the Flutter `pair_request`/`approve_request` flow.
`docs/PROTOCOL.md` (v1) remains the source of truth for LAN v1 and is frozen
for breaking changes. Update this file before code for any wire change,
following `AGENTS.md`.

## 1. Goals and compatibility

- Keep v1 messages, binary frames and close codes unchanged on LAN.
- Add device identity, session grants, permissions, attended/unattended flows
  and transport-independent sessions.
- One session protocol runs over every transport: LAN TLS, direct internet TLS,
  or TLS through a byte relay. The relay is transparent at this layer.
- Version negotiation: v1 handshake stays `v = 1`. v2 uses `v = 2` in a new
  handshake. A server accepts both on LAN; internet profiles accept only v2
  with a device key. A client that receives `unsupported` closes with 4402 as
  in v1.
- No silent downgrade: a client that holds a v2 device key never falls back
  to v1 or to legacy-token auth on any profile (§3.3). Legacy bearer tokens
  are valid only on the `lan` profile.

## 2. Transport profiles

| Profile | When used | Path / listener | Notes |
|---|---|---|---|
| `lan` | Same network, current v1 path | PC inbound TCP 8765 (private sources only) | v1 or v2 handshake; mDNS discovery; QR pairing |
| `internet-direct` | Optional post-MVP upgrade (R8); not in v2.0 MVP | Negotiated direct path via rendezvous/STUN candidates; no permanent public listener | Same TLS and v2 handshake; traversal method requires a separate ADR; relay stays the fallback |
| `internet-relay` | Default internet path for v2.0 | PC and phone connect outbound to relay | Relay forwards opaque TLS bytes; same session protocol; no public PC listener |

The server sets the transport profile from where the connection arrives: the
existing LAN listener with a private source address, or an outbound relay
tunnel registered by this PC. The PC relay client opens a loopback-only TLS
listener on the same certificate for relay traffic and marks it
`internet-relay`; the LAN listener stays `lan`. A client field or relay header cannot request a
different profile. v2.0 internet supports `lan` and `internet-relay` only. The `internet-direct`
profile is reserved for R8 and is not implemented until the traversal ADR in
`docs/adr/0003-internet-transport.md` is approved. No path adds a permanent
public inbound firewall rule. A direct path, if approved, may create a
temporary NAT mapping from outbound traffic; it does not add a public listener.

All profiles use the same framing and limits:

- Text frames: UTF-8 JSON, one message per frame, ≤ 64 KiB (close **4409**).
- Binary frames: `0x01` screen frame (≤ 512 KiB JPEG, or codec-specific cap
  negotiated later), `0x02` file chunk (17-byte header + ≤ 65,536 B payload),
  1 MiB transport guard (close **1009**). Credit-mode clients may use smaller
  chunks and must wait for `file_credit` before each send; legacy clients keep
  the existing chunk behavior. Credit mode permits chunks up to 256 KiB and
  uses a default 256 KiB credit window; other profiles retain their frame
  guards.
- Keepalive: `ping`/`pong` every 5 s; `n` is the client epoch-millisecond
  timestamp; 15 s of no traffic → close **4000**.
- Unknown text `t` → `error: unknown_type`, keep the socket open.
- Unknown binary type → `error: bad_message`, keep the socket open.

### 2.1 Relay binding

The relay is addressed by opaque ids, not secrets. It must not parse or store
application messages.

```
Phone -> Relay: GET /relay/phone  Authorization: Bearer <session_token>
PC    -> Relay: GET /relay/pc     Authorization: Bearer <pc_token>
Relay -> both : PAIRED (binary frames only)
```

- `route_id` is stable and derived from the PC server identity public key
  (`docs/RENDEZVOUS-RELAY-API.md` §3). It is public, not a secret.
- `pc_token` and `session_token` are short-lived signed Ed25519 tokens bound
  to role, route, expiry and a single-use `jti` (`docs/RENDEZVOUS-RELAY-API.md`
  §4). They prove permission to route to that PC id, not that the device is
  paired with the PC. Tokens travel only in the `Authorization` header; old
  query-string tokens are rejected. The PC still authenticates the device in
  `hello_v2`.
- The relay matches one phone connection to one PC connection, then copies bytes
  both ways with per-session byte/rate limits and idle timeout.
- A relay connection never starts a session by itself.
- **Opaque transport:** the relay carries an end-to-end TLS connection between
  phone and PC. It never terminates TLS, never uses a TLS certificate or
  session private key, never holds the server identity key, device keys,
  pairing codes or session keys, and never parses application frames or
  protocol versions. It forwards bytes unchanged; any change fails TLS
  integrity checks. The relay sees only routing ids, relay tokens, timing and
  byte counts (plus TLS record sizes). It cannot read or alter input, screen
  frames, files, pairing codes or v2 handshake messages. The mandatory
  no-plaintext test in `docs/THREAT-MODEL.md` T-13 verifies this.

## 3. Identity and handshake

### 3.1 Keys and ids

- **Server identity key:** long-lived key pair on the PC. Its SHA-256
  fingerprint is the server identity pinned by the client (in addition to, or
  instead of, the v1 TLS certificate fingerprint for internet profiles).
  The phone obtains the fingerprint out of band (pairing QR or the code screen)
  and verifies the server identity key and handshake signature itself. Host
  identity verification is independent of the relay: a relay match, relay
  token or relay-supplied identity never counts as proof of the PC identity.
- **Cryptography:** use the platform TLS stack and vetted libraries for keys,
  signatures and storage. Evaluate any crypto or key-storage dependency before
  adoption and record the choice. Never implement custom cryptography.
- **Device key:** generated on the phone at first pairing. Public key is sent
  during pairing; private key never leaves the phone.
- **Device id:** 128-bit random value assigned by the PC and bound to the
  device public key. Ids are not secrets.
- Signatures use the key algorithm announced at pairing (recommended Ed25519;
  supports algorithm id in the handshake so a future change is possible).
- Nonce: 32 random bytes from the PC, single-use, 10 s TTL.

### 3.2 Handshake sequence (`v = 2`)

1. Client connects (LAN, direct, or relay) and performs TLS with server
   verification. On internet profiles, the client checks the pinned server
   identity fingerprint.
2. Server sends a challenge immediately after the socket opens:
   ```json
   {"t":"challenge","v":2,"nonce":"<base64url 32 bytes>","server":"MY-PC","os":"windows","identity":"<server key fingerprint>","methods":["device_key","legacy_token"]}
   ```
   `methods` lists only methods allowed on this connection: internet profiles
   send `["device_key"]` only; LAN may also include `"legacy_token"` during
   migration. The server sends nothing else before authentication.
3. Client replies within 5 s:
   ```json
   {"t":"hello_v2","v":2,"device_id":"<32 hex or base64url>","nonce":"<same nonce>","sig":"<base64url signature over nonce + server identity>","device":"Pixel 8","resume_session":"<optional session id>"}
   ```
   - `sig` is a signature by the device private key over a domain-separated
     message containing the nonce, server identity fingerprint and protocol
     version. Exact encoding is settled in the implementation test vectors.
   - Legacy v1 token auth is allowed only on the `lan` profile during the
     migration window:
     ```json
     {"t":"hello_v2","v":2,"device_id":"","nonce":"<nonce>","sig":"","token":"<v1 token>","device":"Pixel 8"}
     ```
     On success the server returns the device record with `legacy: true` and
     the least-privilege v2 permission set (§4.2: `input.pointer`,
     `input.keyboard`, `input.media`, `screen.view`, `files.upload`; no
     `input.system`, `files.download` or `unattended`). The PC can grant more
     later per device. A legacy token is rejected on `internet-relay` (and any
     future internet profile) with `error: forbidden`, close **4403**.
     Legacy-token sessions are always `trusted_attended` and never unattended.
     Legacy clients that send the v1 `hello` are still handled by the v1
     handshake on LAN, receive the v1 `hello_ok` and keep v1 behaviour.
4. Server verifies the device record, signature, nonce freshness, revocation
   state, trust state (attended vs unattended), transport restrictions and
   permissions. On failure: `error` + close **4401** (auth) or **4403**
   (forbidden; see §8). On success:
   ```json
   {"t":"hello_ok","v":2,"server":"MY-PC","os":"windows","caps":["mouse","keyboard","screen","media","files","system"],"session":{...},"permissions":[...],"clock":"..."}
   ```
   `caps` remains the server's usable capabilities. `permissions` is the
   subset granted to this device. `session` is defined in §4. Server status
   (R7): v2 `hello_ok` carries additive `permissions` and, while approval is
   pending, `pending: true`; both fields are omitted on v1 and when not
   needed, so v1 golden output is unchanged.
5. If the device is `attended_only`, or is `trusted_attended` on an internet
   profile, the server returns a session in `pending` state and the client
   must complete approval (§5) before any input, screen or file message is
   accepted. Anything else before approval → `error: not_approved`.
   `trusted_attended` on LAN starts `active` without a new approval. A legacy
   v1 token used in `hello_v2` on LAN maps to `trusted_attended` with
   `legacy: true` and the least-privilege v2 permission set (§4.2); it cannot
   authenticate on internet profiles.

- `v` mismatch → `error: unsupported`, close **4402**.
- Missing handshake for 5 s → close **4401**.
- A second handshake on the same socket → `error: bad_message`.

### 3.3 Downgrade prevention

- The server fixes the profile and allowed auth methods before the handshake.
  On `internet-relay` it accepts only `hello_v2` with a valid device-key
  signature. A v1 `hello`, a `hello_v2` with a legacy token, or a v2 handshake
  without a device-key signature gets `error: forbidden`, close **4403**.
- A v2 client that has a device key requires `v = 2` and `device_key` in the
  challenge. If the challenge has a lower `v`, lacks `device_key` or offers
  only legacy methods, the client closes **4402** and does not retry with v1
  or a token. It never downgrades silently.
- LAN fallback is allowed only for a device record with no device key (an old
  install with a legacy token), only on the LAN profile, and only after the
  user is told that v2 is unavailable. A stored v2 device key never uses this
  path.
- TLS 1.2 minimum, prefer 1.3. Internet profiles require the pinned server
  identity key; a pin change closes **4426**. No plaintext fallback exists.
- The protocol version is fixed for the connection after handshake. A second
  handshake, or a message that tries to change version or auth mode, gets
  `error: bad_message` and is not processed.
- The relay cannot change the version or auth mode: it cannot read or modify
  the end-to-end TLS stream (§2.1).

## 4. Sessions and permissions

### 4.1 Session object

```json
{
  "id": "s_7f3a...",
  "state": "active | pending",
  "mode": "pc_remote | remote_desktop",
  "transport": "lan | internet-direct | internet-relay",
  "controller": true,
  "device_id": "d_...",
  "unattended": false,
  "expires_at": 1767225600,
  "idle_timeout_s": 900
}
```

- A session is created only after successful handshake. One connection has one
  session.
- `controller: true` means this session owns input. A session without
  controller may still receive screen frames (if `screen.view` is granted) but
  input messages are rejected with `error: controller_busy`.
- On v2, at most one session per PC has `controller: true`. A client can ask
  for control; the PC grants it if free or after policy approval.
- Desktop capabilities follow the desktop state reported by the interactive
  agent. The unlocked `Default` desktop always allows screen and input. The
  lock screen, UAC secure desktop and sign-in screen are available to attended
  sessions only when the agent has secure-desktop access (LocalSystem in the
  active console session) and reports it; otherwise they return
  `error: not_available`. Unattended sessions require an unlocked desktop and
  get `error: not_available` on lock, secure and sign-in states. A desktop
  transition releases held input and keeps an authorized session connected.
  No active desktop always reports `error: not_available`. The session may stay
  connected for status and other permitted features. Unattended mode never
  unlocks or bypasses Windows security. Real Windows 10/11 verification is
  still open.
- `expires_at` is the absolute session end. Unattended sessions default to 7
  days and must have a non-zero value; attended LAN v2 sessions may use `0` for
  no absolute limit when PC policy allows it. `idle_timeout_s` closes an
  authenticated v2 session after no accepted user activity; the default is
  900 s and the exact activity list is in §4.1.1. Heartbeats keep the socket
  alive but do not extend `idle_timeout_s` or `expires_at`. Unattended
  sessions cannot disable either limit. On expiry the server closes the
  session and releases held input. Reconnect needs a fresh `hello_v2`;
  while the device stays `trusted_unattended`, no person at the PC is needed.
- Reconnect with `resume_session` is allowed only within a short grace window
  (recommended 120 s) after an unclean drop and only for the same device id.
  The old session is closed; held input is released. A resume never bypasses
  expiry or active-desktop checks, and the idle timer starts fresh at the new
  `hello_ok`.

### 4.1.1 Idle activity list

For an active session the idle timer starts at `hello_ok` (or at
`session_approved` when the session began `pending`). It resets only when the
server accepts a client-to-server message in the left column. The message must
pass authentication, version, permission and controller checks first.

| Resets idle timer | Does not reset idle timer |
|---|---|
| `move`, `click`, `down`, `up`, `scroll`, `zoom`, `tap_abs`, `pointer_abs` | `ping`, `pong` |
| `text`, `key`, `hotkey` | `screen_ack` (automatic flow control) |
| `media`, `present`, `system` | `file_progress`, `file_credit`, `file_ok` (server replies) |
| `screen_start`, `screen_update`, `screen_stop` | `hello_ok`, `caps`, `permissions`, `trust_changed`, `control_granted`, `control_denied`, `session_approved`, `screen_info` and screen frames (server pushes) |
| `file_begin`, each accepted `0x02` chunk, `file_end`, `file_cancel` | Rejected messages (`error`), rate-limited or forbidden messages, unknown types |
| `control_request` | Pairing messages sent before a session exists |

- An approved 900 s passive-viewer timeout applies in v2.0: a passive viewer
  that only receives screen frames and sends `screen_ack` closes after
  `idle_timeout_s` (default 900 s). This is intentional: an abandoned
  unattended session must not stay open. Clients show the timeout and send
  input only as the user acts.
- `idle_timeout_s = 0` (disabled) is allowed only for attended LAN v2 sessions
  when the PC policy permits it. Unattended sessions must have a positive
  `expires_at` and a positive `idle_timeout_s`; the PC can change the values
  but cannot disable them.
- A `pending` session must be approved within the approval-code TTL (≤ 120 s)
  or it closes with **4401**. Pending time does not count as activity; the
  idle timer starts when the session becomes active.
- The 15 s transport traffic timeout still applies separately. `ping`/`pong`
  keeps the socket alive but does not change `last_activity`.
- Server status (R7): `trusted_unattended` sessions get `expires_at` and
  `idle_timeout_s` from `Settings.unattended_session_max_s` (default 7 days)
  and `Settings.unattended_idle_timeout_s` (default 900 s); both must be
  positive. Attended v2 sessions have no absolute limit and use 900 s idle.
  The exact idle list is enforced in dispatch; absolute expiry closes
  **4401** and idle closes **4000**. Turning unattended off closes live
  sessions **4401** at once.

### 4.2 Permission names

| Permission | Feature |
|---|---|
| `input.pointer` | `move`, `click`, `down`, `up`, `scroll`, `zoom`, `tap_abs`, `pointer_abs` |
| `input.keyboard` | `text`, `key`, `hotkey` |
| `input.media` | `media`, `present` |
| `input.system` | `system` (and only when server `system` cap is present) |
| `screen.view` | `screen_start`, `screen_update`, `screen_ack`, screen frames |
| `files.upload` | `file_begin`, `file_credit_request`, server `file_credit`, `file_end`, `file_cancel`, `0x02` chunks |
| `files.download` | future PC → phone transfer (not implemented) |
| `unattended` | device may connect without attended approval |

Server push message:
```json
{"t":"permissions","permissions":["input.pointer","input.keyboard","screen.view","files.upload"],"session":"s_..."}
```
Sent at handshake and whenever the PC changes the device's permissions.
Removing a permission takes effect immediately: the next message for that
feature gets `error: forbidden`; an active screen stream or file transfer for
that feature is stopped and its partial file deleted.

Server status (R7): changing a device's permissions or trust updates the store
and every live v2 session for that device gets `permissions` and
`trust_changed` pushes. Removing `screen.view` stops the stream and releases
the pointer; removing `files.upload` cancels active uploads and deletes their
`.part` files; removing any input permission releases held buttons and keys.
`input.system` is checked only for v2 sessions; v1 keeps the server capability
rule. A `trusted_unattended` device must also hold the `unattended` permission;
trust without it is treated as pending approval.

### 4.2.1 R10 file backpressure and quotas

A client adds `"credit":true` to `file_begin` to request credit-based flow
control. The server replies:

```json
{"t":"file_credit","id":"u1","bytes":262144}
```

`bytes` is a positive allowance of unsent file bytes for that transfer. The
client sends no more than its remaining allowance and waits for more credit.
Each accepted chunk consumes allowance. When the allowance reaches zero, the
client sends `{"t":"file_credit_request","id":"u1"}`. The server grants the
next window only after that request, so senders cannot build an unbounded
queue. Credit mode permits chunks up to 256 KiB. Legacy clients omit `credit`
and keep the existing 65,536-byte chunk behavior.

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

### 4.3 Control handoff (v2 default)

```json
{"t":"control_request"}
```
Server replies with one of:
```json
{"t":"control_granted","session":"s_..."}
{"t":"control_denied","code":"controller_busy","holder":"<device name>"}
```
When the holder disconnects, is revoked, or releases control, the server sends
`control_granted` to a waiting session if policy allows. LAN v1 sessions keep
the v1 multi-client rule for compatibility; v2 sessions follow the single
controller rule. Do not mix the two rules on one session.

## 5. Pairing and trust messages

### 5.1 Attended pairing (LAN or internet)

The PC displays a one-time 6-digit code. On LAN, the existing QR/`POST /pair`
remains valid for v1 clients. For v2 (especially over internet):

```json
{"t":"pair_request","code":"123456","device":"Pixel 8","device_key":"<base64url public key>","alg":"ed25519","remember":true}
```
Server response:
```json
{"t":"pair_ok","device_id":"d_...","server_identity":"<fingerprint>","trust":"trusted_attended","permissions":[...]}
```
Errors: `auth_failed`, `rate_limited`, `not_available` (paused), `bad_message`.

Code rules (v2 pairing and session approval):

- Exactly 6 ASCII digits from `secrets.randbelow(10**6)`. Each active flow
  gets its own code (the v1 process-wide single code stays only for v1
  `POST /pair` and QR). Concurrent flows do not invalidate each other.
- LAN QR compatibility: the QR URL still carries the v1 process-wide code;
  on the LAN profile `pair_request` also accepts and consumes that QR code
  once under the same TTL, attempt and single-use rules. Relay/internet
  profiles accept only per-flow codes.
- TTL: default 120 s and hard maximum 120 s. An expired code fails with
  `auth_failed`.
- Single use: the first successful `pair_request` consumes the code
  atomically; concurrent requests with the same code cannot both succeed. A
  used or expired code never works again. Pairing and approval never share a
  code.
- Attempts: 5 wrong attempts burn the code. A burned code fails with
  `auth_failed` until the PC shows a new code.
- Layered rate limits and cooldown: at most 20 pairing/approval requests per
  minute per PC globally (default `pairing_global_rate_per_min`). After 5
  failures from one source within 5 minutes, that source is locked out for 5
  minutes (`rate_limited`). Repeated abuse after lockout closes the socket with
  **4413**. On internet profiles the phone's source IP is the relay egress
  address, so per-source limits MUST also key on the relay route id (and the
  device id after handshake); an IP-only key would lock unrelated relay users
  or let one attacker spread attempts. Per-flow, per-source/route and global
  limits are separate layers: one abusive source must not exhaust the global
  limit for other users, and the global limit must still cap total load.
- Codes travel only inside the end-to-end TLS session and are never written to
  logs, errors or audit events.

These rules extend the existing v1 counters in `auth/pairing.py`; the store
must be per flow, not one process-wide code. The layered counters are now
implemented in `PairingManager` and used by v1 `POST /pair` and
`approve_request`: relay paths key on `route_id` before device binding and on
the authenticated `device_id` after handshake (never the shared relay egress
IP), lockout applies to that source key, and the per-PC global bucket counts
only requests that pass the per-source layer.
Repeated requests after lockout return `rate_limited` and the third closes the
socket with **4413**.

On success the PC records the device as `trusted_attended` when
`remember=true`, otherwise `attended_only`. Unattended is **never** set by
`pair_request`; it requires the PC-side per-device toggle.

Server status: `pair_request` is handled before authentication on the same
WebSocket. Each flow has its own code from `PairingManager.create_flow`; the
code is consumed atomically, uses the layered limits in §5.1, and creates a
key-only device record (no legacy token). A tray action (`Show pairing code`)
creates a flow and the tray shows the code until it expires or is used; the
code is never logged.

LAN client compatibility (Flutter): a code from the PC QR code is first sent
to `POST /pair` with the optional `public_key` field. The current server keeps
the v1 response fields and also returns `device_id`, `server_key`, `fingerprint`
(the server identity fingerprint), `relay_url` and `route_id`; when `device_id`
and `fingerprint` are present the client discards the returned bearer token and
connects with `hello_v2` using its device key. An old v1 server omits those
fields, so the client keeps the token and uses v1 `hello`. A code from the
manual tab is first sent as v2 `pair_request` (it may be a per-flow tray code);
the client falls back to `POST /pair` only when the PC does not speak v2
(`no_challenge`, `closed`, `unsupported`, `unknown_type`). Wrong codes
(`auth_failed`), rate limits and timeouts never retry on the other endpoint,
so pairing attempts are not double-counted. `pair_request` waits at most 3 s
for `challenge` before treating the PC as v1. Wrong codes count for every
active pair flow, so concurrent flows burn after 5 wrong attempts.

### 5.2 Attended session approval

For a device that needs approval each session (`attended_only`, or
`trusted_attended` on internet), the PC displays a fresh one-time code or an
approval prompt:

```json
{"t":"approve_request","code":"654321"}
```

- Client shows the code screen; user enters the fresh code shown on the PC and
  sends the same message back with the code filled in. The code prompt on the
  PC comes first; tray Accept/Reject is a later enhancement.
- The PC validates the code with the §5.1 rules: fresh code, ≤ 120 s TTL,
  single use, 5 attempts, per-route/device and global rate limits, 5-minute
  cooldown. A pending session closes with **4401** if it is not approved within
  the code TTL.
- Success: server sends `session_approved` and the session moves from
`pending` to `active`.
- Failure: `auth_failed`; repeated failures follow the existing lockout and
  close **4413** after abuse.
- Server status: each pending session gets its own approval flow code. The
  server creates it at `hello_ok`, sends `pending: true` in `hello_ok`, and
  notifies the PC-side callback (`on_approval_required`). The tray shows the
  device and code in its menu and sends a notification. The Flutter client
  shows an approval-code screen and sends `approve_request`; a wrong code
  keeps the pairing and shows an error, and `session_approved` opens the
  normal controls. Until approval, only `ping` and `approve_request` are
  accepted; other messages get `error: not_approved`. Pending sessions include
  `attended_only` devices and `trusted_attended` devices on internet profiles.

### 5.3 Trust and permission admin (PC-local only)

These actions are tray/service UI actions, not network messages. The server
pushes the resulting state to connected devices:

```json
{"t":"trust_changed","trust":"trusted_unattended","permissions":[...]}
```

Turning `unattended` off or revoking a device closes affected pending and live
sessions immediately. Other permission changes take effect at the next message
and stop the affected stream/transfer. Revocation has no network request/ack
from the phone; the phone sees close **4401**.

Server status (R7): the PC tray **Devices** submenu shows trust state, last
seen time and per-device permission toggles, plus an **Unattended access**
toggle that asks for confirmation before enabling or disabling. Permission
and trust changes are pushed to live sessions as `permissions` and
`trust_changed`. `Revoke all` and single-device revoke work for key-only v2
devices as well as legacy tokens; a live session closes **4401** in under 2 s. Local audit events
(JSON lines in `audit.log`) record pairing, approval request/grant, permission
and unattended changes, revoke/revoke-all, session start/end and file saved.
Codes, tokens, keys and typed text are never written to the audit log.

## 6. Feature messages

All v1 feature messages keep their v1 shape and rules unless listed here.

### 6.1 Screen streaming

- `screen_start` gains optional fields: `codec` (`"jpeg" | "avc1" | ...`,
  default `"jpeg"`) and `bitrate_kbps` (optional hint, 100–20000). v1 servers
  ignore unknown fields.
- Server `screen_info` gains optional `codec` and `stream_id`. Clients that do
  not know a codec must fall back to `"jpeg"`.
- A server that supports a new codec only for v2 sessions must reject an
  unsupported codec with `error: unsupported_codec`, not `bad_message`.
- Binary `0x01` remains the screen frame envelope. For non-JPEG codecs the
  payload is the encoded bitstream with the same 9-byte header; a later
  revision may define frame flags (keyframe) in a new type byte.
- Backpressure, acks, monitor switching, pointer release on stop/monitor
  change/disconnect and the 512 KiB JPEG cap stay as in v1. WebRTC transport
  (if added later) will carry media on its own track; this section covers the
  WebSocket-based path.
- Screen capture and screen control fail with `error: not_available` while no
  active Windows desktop exists, and for lock, secure and sign-in states when
  the agent lacks secure-desktop access or the session is unattended (see
  §4.1). The streamer re-emits `screen_info` when a desktop transition changes
  the geometry.

### 6.2 File transfer

- Keep `file_begin` / `0x02` / `file_end` / `file_ok` / `file_progress` /
  `file_cancel`, sanitizer and SHA-256 rules from v1.
- v2 adds optional `direction` (`"to_pc"` default) for future PC → phone; do
  not implement `from_pc` yet.
- Flow control uses the additive contract in §4.2.1: `file_begin` may set
  `"credit":true`, and the server replies `file_credit` with `bytes`. Later
  windows require a client `file_credit_request` with the same `id`. That
  request has only `t` and `id`; the server `file_credit` reply also has
  `bytes`. The client must wait for credit before sending each chunk. Legacy
  clients omit `credit` and retain the v1 chunk behavior.
- Quotas: server may reject `file_begin` with `too_large` or `forbidden`
  (disk floor, per-device total quota, per-PC active uploads). These are
  server policy, not client-visible new message types. R10 raises the default
  relay session cap to 600,000,000 bytes so a 500 MB upload can pass with
  protocol overhead; screen, control and file bytes still share that budget.
- Abandoned uploads expire after `file_transfer_idle_timeout_s` (default
  300 s) with no accepted chunk or granted credit request (§4.2.1).
  Expiry deletes the `.part` file and releases the quota reservation; later
  messages for the transfer `id` get `bad_message`.
- Progress cadence remains ≤ 1 message per 500 ms per transfer.

### 6.3 Input and system

- Unchanged message shapes and validation.
- For v2 sessions the server checks the session permission and controller role
  before dispatch (§4).
- Input requires an active Windows desktop. Lock, secure and sign-in states
  need secure-desktop access for attended sessions; otherwise, and for all
  unattended sessions, they return `error: not_available` (see §4.1).
- `system` still requires both the `input.system` permission and the server
  `system` capability.

## 7. Error codes

Existing v1 codes remain: `auth_failed`, `unknown_type`, `bad_message`,
`bad_key`, `rate_limited`, `forbidden`, `unsupported`, `not_available`,
`internal`, `too_large`, `duplicate_id`, `checksum_mismatch`, `cancelled`.

New v2 codes:

| Code | Meaning |
|---|---|
| `not_approved` | Session is pending attended approval; no feature messages accepted yet |
| `controller_busy` | Another v2 session owns input |
| `unsupported_codec` | Requested screen codec is not supported |
| `flow_control_required` | File transfer needs v2 credit flow control |

Error `id` is included for `file_*` failures as in v1. Never put tokens, codes
or typed text in `msg`.

## 8. Close codes

v1 codes stay: 1000, 4000, 4001, 4002, 4009, 4013 (existing values: 4000 idle,
4401 auth, 4402 version, 4409 frame size, 4413 rate limit abuse).

Add:

| Code | Meaning |
|---|---|
| 4403 | Forbidden: authenticated device lacks permission for this transport/action at handshake, or a v1 handshake / legacy token was used on an internet profile |
| 4426 | Device or server identity key changed unexpectedly; client must re-pair |

## 9. Versioning and compatibility

- v1 and v2 coexist. The server accepts the v1 `hello` on LAN and the v2
  `hello_v2` on any profile. Clients prefer v2 when available.
- Internet profiles accept only v2 device-key auth. v1 handshakes and legacy
  bearer tokens are rejected on internet profiles with close **4403**.
- A v2 client with a device key never falls back to v1 or legacy auth. LAN
  fallback exists only for legacy-token records without a device key (§3.3).
- Additive optional fields and new message types keep the same major version
  as in v1 §9. Breaking changes bump the major version.
- A v2-only message sent to a v1 server gets `unknown_type`; clients must
  degrade gracefully and keep the socket open.
- The relay is version-agnostic. It must forward the bytes without inspecting
  application messages or versions.
- Update this file before both server and client code, and add test vectors
  for signatures and nonce rejection before shipping v2.

## 10. Open points to settle before coding v2

1. Exact signature message encoding and algorithm identifiers (test vectors).
2. Server identity key storage/rotation format and how it relates to the TLS
   certificate key (one key or separate signing key), using a vetted library
   and no custom cryptography.
3. Crypto and key-storage dependency choice (evaluate before adoption; record
   in an ADR or milestone note).
4. ~~`file_credit` credit accounting details (bytes vs chunks, refill frequency).~~ Settled in R10 §4.2.1 and §6.2: byte allowances, 256 KiB windows and request-driven refills.
5. Rendezvous/relay wire API is specified in
   `docs/RENDEZVOUS-RELAY-API.md`; open hosting and key-pinning decisions are
   listed there.
6. Relay hosting, domain, owner, signing key and bandwidth budget (human
   decision before R6 hosting; not selected in these docs).
7. Direct-path traversal method and deployment gate (separate ADR before R8).
8. WebRTC/H.264/TURN decision and dependency approval (R9).

## 11. Signature test vectors (R5)

Example signing input (domain-separated, UTF-8):

```
d_example:example-nonce:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
```

The device signs this exact byte string with its Ed25519 private key. The
server recomputes the same string using the pinned server fingerprint and
verifies the signature. A mismatch, a reused nonce, a revoked device key or a
wrong server fingerprint fails with `auth_failed` and close **4401**.
