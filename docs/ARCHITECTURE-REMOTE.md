# PocketDesk next-phase architecture (LAN + internet)

Status: approved design, no feature code written yet. This document builds on
the current repository audit (`docs/AUDIT.md`) and the decisions in
`docs/adr/`. It covers the modular target architecture, internet connectivity
evaluation, attended/unattended access, migration and measurable acceptance
criteria. The current v1 LAN architecture in `docs/ARCHITECTURE.md` remains
valid and must keep working.

## 1. Product experiences

| Experience | Features | Primary transport |
|---|---|---|
| **PC Remote** | Touchpad, mouse, keyboard, shortcuts, media/system keys, scroll rail | Control channel (small messages) |
| **Remote Desktop** | Live screen, remote input on the stream, phone → PC files, later PC → phone files | Control channel + screen media + file stream |

Both experiences run over a **LAN path** (works today) and an **internet path**
(new). Both support **attended** (someone at the PC approves) and **unattended**
(pre-trusted device) access.

Out of scope: desktop client, gamepad, audio streaming, multi-user PC accounts,
remote BIOS control. Lock-screen, sign-in, UAC and secure desktop interaction is
in scope as a required feature and is implemented through the service/agent
architecture without weakening Windows security or bypassing authentication.

## 2. Target component model

```
Android client (Flutter)
  core/transport        LAN TLS WS | outbound relay TLS channel (direct only after R8 ADR) | WebRTC media (later)
  core/identity         device key pair (Keystore/Keychain-backed)
  core/session          session state, capability/consent, recovery
  features/*            touchpad, keyboard, screen, media, files, settings, trust/consent UI

Windows PC
  Service (SYSTEM or LocalService, background)
    identity/          server identity key, trusted-device store, pairing code state
    rendezvous client  outbound link to rendezvous/relay (internet path)
    network gateway    LAN TLS listener (v1 kept) + outbound relay session path (no public internet listener)
    policy             device permissions, attended/unattended rules, session grants
    session manager    session lifecycle, audit events, revocation fan-out
    relay client       outbound byte forwarding through relay (v2.0 internet path)
        |  local IPC (named pipe, ACL-restricted, length-prefixed JSON + handle passing)
        v
  Interactive user agent (one per logged-in user session, tray + panic hotkey)
    screen capture     mss + cursor + idle + shared frame pipeline (per monitor)
    encoding           JPEG now; H.264/VP8 later for WebRTC
    input agent        mouse/keyboard/media/system injectors + InputArbiter
    tray/UI            status, trusted devices, approval prompt, pause/panic
  Rendezvous/relay (internet, optional self-hosted)
    rendezvous         device directory + authenticated signaling/redirect (no payload keys)
    relay              byte forwarding of TLS between client and PC (cannot read payload)
```

### 2.1 Why the service + agent split

A Windows service cannot capture the desktop or inject input (session 0
isolation). The current single process works for attended use because it runs
as the logged-in user. Unattended use needs the server to start before login
and to survive tray restarts, while capture/input must still run inside the
user session. Therefore:

- **Service** owns identity, trusted devices, network listeners, policy,
  sessions, rendezvous/relay links, and audit. It never captures or injects.
- **Interactive agent** owns screen capture, encoding, input injection, tray
  and approval UI. It talks to the service over a local named pipe. The pipe is
  ACL-restricted to LocalSystem and Administrators (`FILE_FLAG_FIRST_PIPE_INSTANCE`,
  remote clients rejected); messages also require the shared IPC token and
  service-issued session handles. Device tokens never cross the pipe. Loopback
  TCP with the same token is the fallback when the pipe is unavailable.
- **LAN v1 compatibility:** the existing single process remains as a supported
  mode ("portable / development") until the split passes its own acceptance
  tests. The split must not change v1 wire behaviour.

If no user is logged in, the PC can accept a connection and report "no active
desktop". The service omits `screen`, `mouse`, `keyboard`, `media` and
`system` capabilities and rejects those requests with `not_available`; other
permitted features stay subject to policy. It never unlocks the lock screen.

Secure desktop, lock-screen, sign-in and UAC support is a required product
feature, not an excluded one. It is implemented in the service/agent path:

| Desktop state | Detection | Capture and input mechanism | Policy |
|---|---|---|---|
| `active` | Input desktop is `Default` and the agent is in the active console session | Agent calls `mss`/`SendInput`/`pynput` on the user desktop | Screen/input allowed for attended and unattended sessions |
| `locked` | Input desktop is `Winlogon` and a user name exists for the session | Agent must be LocalSystem in the active session; each call opens the input desktop and calls `SetThreadDesktop` on the worker thread, then restores the previous desktop | Allowed for attended sessions with secure-desktop access; unattended sessions get `not_available`; held input is released and the session stays connected |
| `sign_in` | Input desktop is `Winlogon` and the session has no user name | Same secure-desktop transition as `locked` | Same as `locked`; Windows sign-in is never bypassed |
| `secure` | Input desktop is `Winlogon` while `consent.exe` runs, or any other non-`Default` desktop | Same secure-desktop transition as `locked` | Same as `locked`; UAC is never auto-approved or weakened |
| `none` | No active console session, agent in another session, or the input desktop cannot be opened | No capture or input | Desktop capabilities omitted and requests return `not_available` |

The agent reports its state and `secure_desktop` capability over the local IPC
handshake and heartbeat. The service updates caps and keeps the session alive
across lock/secure transitions. Local IPC uses an ACL-restricted named pipe on
Windows, with loopback TCP plus the shared token file as the fallback; both use
a per-connection session handle. The service wrapper launches the agent as
LocalSystem in the active console session (`TokenSessionId` +
`CreateProcessAsUserW`) and restarts it on exit or session change. Real Windows
10 and Windows 11 verification is still open; until the agent has
secure-desktop access, lock/sign-in/UAC states return `not_available`. It must
not weaken UAC or Windows security.

### 2.2 Module boundaries

| Module | Responsibility | Must not do |
|---|---|---|
| `identity` | Device id, public keys, pairing records, certificate/key rotation | Authorize actions |
| `auth` | Pairing code validation, challenge-response, session grant issuance/expiry, lockout | Touch injectors or screen |
| `session` | Session records, permission set, owner/controller role, lifecycle, audit | Encode or capture directly |
| `transport` | Framing, heartbeats, backpressure per connection, message dispatch to session | Contain feature logic |
| `input` | Input arbiter, held-state per session, injector interfaces, coalescing, rate limits | Know about devices or pairing |
| `screen` | Shared capture per monitor, idle detection, subscriptions per session | Kill the actor loop on subscriber errors |
| `encoding` | JPEG/H.264 encoders, frame sequence, bitrate/quality adaptation | Own WebSocket connections |
| `files` | Transfer sessions, sanitizer, hashing, quotas, flow control | Choose final path outside `Received/` |
| `policy` | Evaluate device permission + attended/unattended rules per request | Be spread across handlers |

The R1 behaviour-neutral split divided the old `transport/ws_server.py` into
`session.py`, `input_handler.py`, `screen_handler.py`, `file_handler.py` and
the transport router in `ws_server.py`. New features build on those modules
(`docs/AUDIT.md` §3.2).

## 3. Identity, authentication, sessions

### 3.1 Identity

- **Server identity:** long-term key pair stored in the service config dir
  (owner ACL). Current self-signed TLS cert stays for v1. For v2, expose a
  stable **server public key fingerprint** independent of LAN IP and
  certificate SAN. The QR and trusted-device record pin this key, not just a
  cert that changes with DHCP. Host identity verification is independent of
  the relay: the phone verifies the pinned key and server signature itself;
  a relay match, relay token or relay-supplied identity never counts. Use
  vetted crypto libraries only; evaluate any crypto/key-storage dependency
  before adoption and never implement custom cryptography.
- **Device identity:** each phone install generates a key pair (recommended:
  Ed25519; store the private key in Android Keystore/Flutter secure storage;
  hardware-backed generation only if it does not add a heavy dependency).
  The device id is a random 128-bit id chosen by the server at pairing and
  bound to that public key.
- **Migration:** existing v1 device records (token hash + name) remain valid
  on LAN with a legacy-token auth marker and trust state `trusted_attended`.
  On the first v2 connection from a paired install, the server can upgrade the
  record by binding a device key after an explicit authenticated message. No
  forced re-pair for LAN users. Legacy-token auth is LAN-only.

### 3.2 Authentication

- **LAN v1:** unchanged (`hello` with bearer token over pinned TLS).
- **V2 / internet:** TLS 1.2+ (prefer 1.3) end-to-end between phone and PC,
  with pinning against the server public key; then a `hello_v2` carrying the
  device id and a signature over a server nonce (challenge-response). No
  replay is possible because the nonce is single-use and expires in 10 s.
- **No silent downgrade:** the server sets the profile (LAN listener or relay
  tunnel) from where the connection arrives. Internet profiles accept only v2
  device-key auth; v1 `hello` and legacy tokens get close **4403**. A v2
  client with a device key requires `v = 2` and `device_key` in the challenge
  and closes **4402** otherwise; it never falls back to v1 or a token. LAN v1
  fallback exists only for legacy records with no device key, after warning
  the user. Version is fixed per connection.
- **Session grant:** after successful auth, the server issues a session id and
  permission set for that connection. Grants are not persisted; a reconnect
  re-authenticates. Unattended sessions have an absolute expiry (initial
  default 7 days) and an inactivity timeout (initial default 900 s). Both are
  configurable on the PC and cannot be disabled for unattended sessions.
  Heartbeats do not count as activity and do not extend either limit. Expiry
  closes the session and releases held input. Attended LAN v2 sessions may use
  no absolute limit; v1 LAN keeps its current behaviour.
- **Pairing:**
  - LAN attended: current QR + one-time 6-digit code. Add device key binding.
  - Internet attended: PC shows a one-time code (6 digits, TTL default and
    hard maximum 120 s). Phone connects through rendezvous/relay and sends
    `pair_request` with code + device public key; PC accepts and records the
    device as trusted (or "attended only"). Each flow has its own code; the
    first success consumes it atomically. Five wrong attempts burn it. Rate
    limits from `auth/pairing.py` apply with a multi-pairing store: 20
    requests/min per PC globally, and 5 failures in 5 min per source lock that
    source for 5 min. On the relay path, per-source limits also key on the
    relay route id and device id because the source IP is the relay egress
    address. Approval codes follow the same rules.
  - Unattended: only a previously trusted device in `trusted_unattended` state
    (with the `unattended` permission) can connect without approval. The PC
    must enable that state per device. Input and screen still require an
    active unlocked Windows desktop.
- **Do not** rely on the relay for authentication. The PC authenticates the
  phone end-to-end, even when the relay forwards the bytes.
- **Legacy credentials:** v1 bearer tokens (and the v2 `legacy_token` method)
  work only on LAN, map to `trusted_attended` with a legacy marker, and never
  grant unattended access. They cannot be used on internet profiles. A legacy
  token used through `hello_v2` gets the least-privilege v2 permission set
  (system, download and unattended off); a v1 `hello` session keeps v1
  behaviour.

### 3.3 Sessions and permissions

Every connection creates a session record:

```
session_id, device_id, transport (lan | direct | relay | webrtc),
mode (pc_remote | remote_desktop), permissions, controller(bool),
consent (approved_by | unattended_policy), started_at, last_activity,
remote_addr_label, state (pending | active | closing)
```

Permissions are per device, default least privilege:

| Permission | Default | Notes |
|---|---|---|
| `input.pointer` | on (PC Remote / Remote Desktop) | Mouse, touchpad, scroll |
| `input.keyboard` | on | Keyboard, text, hotkeys |
| `input.media` | on | Media/presentation |
| `input.system` | **off** | Lock/sleep; must be enabled on PC |
| `screen.view` | on | Screen streaming |
| `files.upload` | on | Phone → PC |
| `files.download` | off | PC → phone (later) |
| `unattended` | **off** | Allows connection without an attended approval |

- **Idle activity:** the idle timer resets only on accepted client feature or
  control messages listed in `docs/PROTOCOL-V2.md` §4.1.1 (input, screen
  control, file chunks, control request). `ping`/`pong`, `screen_ack`, server
  pushes and rejected messages do not reset it. Unattended sessions cannot
  disable the timer.
- **Default single controller:** at most one session holds the input role at a
  time. A second session may view the screen if allowed, but input is refused
  with `controller_busy` until control is handed over. This is a change from
  v1 (where every client could inject) and must be gated by protocol/feature
  flag for v1 compatibility. Recommendation: LAN v1 keeps multi-client input
  for backward compatibility; new v2 sessions use the single-controller rule.
- **Revocation:** removing a device records revocation in the trusted store,
  closes all its live sessions immediately (< 2 s target), and the relay link
  drops the stream. Pending grants for that device are invalidated. Revocation
  does not require the device to be online.
- **Audit:** append-only local event log (session start/end, pairing, approval,
  revoke, permission change, file saved). No tokens, codes or typed text.

## 4. Transport evaluation: direct, relay, WebRTC

Internet access has three problems: **finding the PC** (address changes),
**traversing NAT**, and **carrying data efficiently**. They need different
answers.

### 4.1 Approaches considered

| Option | How it works | Pros | Cons | Verdict |
|---|---|---|---|---|
| Manual port forward / VPN | User forwards 8765 or runs Tailscale | No new infra; works today with firewall changes | Not consumer-friendly; no unattended setup; VPN dependency; exposes listener publicly (current LAN filter refuses public peers) | Keep as an expert option; not the product path |
| Rendezvous + **byte relay** over TLS | PC keeps outbound connection to relay; phone connects to relay; relay forwards bytes; TLS and device auth stay end-to-end | Simple for Python server; works on symmetric NAT and restrictive networks; no media codec needed for control/files; reuses v1/v2 protocol inside the tunnel | Extra hop latency; relay bandwidth cost; needs hosted/self-hosted service; relay must be hardened against abuse | **First internet path** |
| Direct TCP/TLS with NAT traversal (ICE/STUN-like hole punching) | Both sides discover public candidate via rendezvous/STUN and connect directly | Lower latency; no relay bandwidth when it works | Needs UDP/TCP hole punching, keepalives, port prediction; corporate networks often block; Python async traversal code and failure modes add risk | Add after relay, behind the same transport interface |
| **WebRTC** (ICE + DTLS-SRTP + DataChannel) | Standard stack: STUN for candidates, TURN for relay, DTLS for encryption, SRTP for video, SCTP DataChannel for control/files | Best for real-time video (H.264/VP8/AV1 with loss resilience and congestion control), P2P when possible, mature browser/Android stacks | Heavy dependency on the Python PC side (`aiortc` + codec/capture integration + Windows hardware encoder); Flutter needs a WebRTC plugin; TURN server operational cost; debugging ICE/TURN is complex; two data paths (DataChannel + media) to secure and test | **Evaluate for screen media, not for first control path** |

### 4.2 Recommendation

1. **Phase A (control + files):** add a **rendezvous + byte relay** path.
   Keep TLS between phone and PC end-to-end through the relay. The relay sees
   only ciphertext and routing metadata (device/PC rendezvous ids, byte
   counts, timing). It never terminates TLS, never holds a certificate or
   session private key, never holds the server identity key or device keys,
   and never parses frames or versions. Use outbound connections from both
   sides, so no inbound port is needed on the PC. Authentication and sessions
   stay in the PC server; the relay only routes a matched connection.
2. **Phase B (direct upgrade, optional after R8):** v2.0 internet uses the
   relay only. Before any direct code, a separate ADR must choose the traversal
   method (for example TCP hole punching or a UDP transport) and its security
   gate. A direct path may create a temporary NAT mapping from outbound
   traffic. It must not add a permanent public listener or firewall rule. Keep
   the same TLS and v2 handshake on every internet path; v1 handshakes and
   legacy tokens stay LAN-only with no fallback. Try direct with a short
   timeout, and fall back to the relay when it fails. If it cannot work
   reliably and securely on common networks, the relay remains the only
   internet path.
3. **Phase C (screen media):** evaluate WebRTC DataChannel for control/files
   and a video track for screen. Before adopting it, measure:
   - PC CPU for H.264/VP8 encode vs current JPEG;
   - bandwidth at 1080p/15–30 fps vs current 0.5 MB/s JPEG;
   - latency and recovery on 2% packet loss and 100 ms RTT;
   - relay/TURN cost and the added dependencies on both platforms.
   Use it only where it beats JPEG-over-TLS by a measurable margin. Keep the
   current `0x01` JPEG stream as a fallback and for LAN.

### 4.3 STUN/TURN/relay requirements

- **Rendezvous:** stable id per PC (server public key fingerprint or hash) and
  per paired device; authenticated registration (signed with server/device key);
  short-lived signed rendezvous tokens; rate limits; no storage of pairing
  codes or plaintext payload. Connectivity checks and connection pairing only.
- **STUN:** only needed for direct candidate discovery (Phase B/WebRTC). A
  public STUN server is standard and cheap; self-hosting avoids third-party DNS
  leaks. Never send pairing codes/tokens through STUN.
- **TURN / relay:** required when both sides are behind symmetric NAT or UDP is
  blocked. Plan capacity for at least one screen stream per relayed session
  (bitrate budget, see §7). Relay must:
  - authenticate both ends before forwarding and bind each stream to one
    session;
  - enforce frame/session/byte-rate limits and idle timeouts (bound abuse);
  - forward opaque end-to-end TLS bytes only: no TLS termination, no TLS
    certificate or private key for the session, no server identity key, device
    keys, pairing codes or session keys, and no parsing of application frames
    or protocol versions; for TURN, forward SRTP/DTLS packets only;
  - key pairing/approval rate limits on route id and device id as well as
    source IP, because relay traffic shares the relay egress IP;
  - not log payload or unnecessary metadata beyond counters; no payload
    inspection;
  - have a clear kill switch (disable relay, PC still works on LAN);
  - pass the no-plaintext marker test (relay logs, captured bytes and process
    memory contain no known application plaintext).
- **Ports/firewall:** the v2.0 relay path needs outbound TCP 443 to the relay
  and rendezvous; STUN/outbound UDP is needed only if R8 direct is approved.
  The installer adds **no** public inbound rule for internet mode. LAN keeps
  the existing private TCP 8765 rule. A direct path, if approved, uses a
  temporary NAT mapping from outbound traffic, not a permanent public listener.

## 5. Input, screen capture, encoding, file transfer

### 5.1 Input

- Keep the injector protocol (`MouseInjector`, `KeyboardInjector`,
  `MediaInjector`) and Windows implementation.
- Move held-state into a per-session `InputArbiter` in the service/agent
  boundary. It tracks which session owns input, the pressed buttons/keys, and
  releases everything on session end, permission change, pause or agent
  restart. This fixes cross-connection conflicts and stale touchpad `_down`
  after a drop (flush a release on disconnect).
- Keep per-connection rate limits and `MoveAccumulator`; add a global cap so
  several sessions cannot exceed a sane OS input rate.
- Keyboard text pacing stays client-side or moves into a shared limiter; do not
  raise the server text bucket without evidence.

### 5.2 Screen capture and encoding

- **Shared capture pipeline per monitor:** one capture loop per monitor in the
  agent; each viewing session subscribes with its own fps/quality/scale
  budget. Drop frames per subscriber when its send buffer is high (existing
  rule). This removes duplicate capture/encode when two viewers watch the same
  monitor.
- **Interfaces:** `ScreenSource` (grab/encode) stays; add `VideoEncoder`
  seam returning encoded frames for JPEG now and H.264/VP8 later. Keep the
  512 KiB frame cap for v1 JPEG; the cap is per encoded frame and must be
  renegotiated for a new frame type.
- **Encoding path:** JPEG baseline for LAN, v1 and the v2.0 internet release
  (JPEG over end-to-end TLS through the relay). H.264/VP8 is evaluated only in
  R9 after measurement and dependency approval. If adopted, prefer hardware
  H.264 (Media Foundation on Windows) with software fallback; keyframe on
  join, on loss recovery and at least every 2 s; adapt bitrate from
  ack/RTT/loss, not only ack lag. WebP is not worth adding (M8 note).
- **Lifecycle:** finish the M8 F9/F10 items already planned (cursor, idle
  cadence, presets, stats, wake lock, background pause, auto-resume) before
  adding a second codec. Do not build two encoders at once.

### 5.3 File transfer

- Keep sanitizer, SHA-256 verification, temporary `.part` writes and
  collision-safe finalize. These are good and tested.
- Add **flow control**: credit-based chunks (client sends up to N unacknowledged
  chunks; server returns window/progress), and write in larger buffers off the
  event loop instead of one `to_thread` call per 32 KiB chunk.
- Add **quotas**: total received bytes per day or per device, free-disk floor,
  and per-PC concurrent transfer limit (not per connection). Check before
  `file_begin` and fail with `too_large` or `forbidden`.
- Resume is a v2.1 candidate: needs transfer offset and a persisted partial
  file policy; do not block the internet MVP on it.
- PC → phone is later; design the protocol with a direction field now, but do
  not implement until phone storage permissions and user prompts are designed.

## 6. Attended/unattended access, device trust, permissions, revocation

### 6.1 Trust states

| State | Meaning | How it is reached | Can connect unattended? |
|---|---|---|---|
| `new` | No trust | Unpaired | No |
| `attended_only` | Device may connect only after a PC-side approval (code or tray accept) each session | Attended pairing or "pair, do not remember" | No |
| `trusted_attended` | Device is remembered; LAN reconnects without approval, internet requires approval | Attended pairing with "remember device" | No |
| `trusted_unattended` | Device may connect with no one at the PC; input/screen still need an active unlocked desktop | Explicit PC-side toggle for this device, admin/PIN confirmation | Yes, within permissions |

- Unattended is **off by default** and must be enabled per device on the PC.
- A device with `unattended` permission can never perform `system` actions
  unless that permission is also explicitly enabled.
- Turning off `unattended` takes effect immediately and closes pending and live
  unattended sessions.
- Screen and input require an active Windows desktop. Lock screen, UAC secure
  desktop and sign-in screen support is implemented through the service/agent
  path and requires the interactive agent to have secure-desktop access
  (LocalSystem in the active console session); otherwise those states return
  `not_available`. Unattended sessions still require an unlocked desktop and
  are rejected with `not_available` on lock/secure/sign-in states. An authorized
  session stays connected across a lock/secure transition. Windows
  authentication is never bypassed or unlocked. Real Windows verification is
  still open. No active desktop always reports `not_available`.
- Unattended sessions have an absolute expiry (initial default 7 days) and an
  inactivity timeout (initial default 900 s), configurable but not disabled
  for unattended sessions. Heartbeats and `screen_ack` do not count as
  activity; only accepted user activity in `docs/PROTOCOL-V2.md` §4.1.1 does
  (a passive viewer closes after the idle timeout). Expiry closes the session
  and releases input; reconnect needs fresh device-key auth and does not need
  a person at the PC while the device stays trusted.
- The PC tray/indicator is always visible while any session is active; a
  hidden remote session is not supported.

### 6.2 Attended approval flow

1. Phone starts a pairing/connect request (LAN QR or internet code).
2. PC shows the event: for internet, a one-time 6-digit code on the tray/QR
   screen; for LAN, the existing QR code. Optional enhancement: tray
   notification with Accept/Reject.
3. Phone sends the code through the authenticated channel; PC validates with
   the code rules (≤ 120 s TTL, single use, 5 attempts, per-route/device and
   global rate limits, 5-minute cooldown), binds the device public key, and
   records the device according to the chosen trust state.
4. The PC shows "Controlled by <device>" and the session starts with the
   device's permission set.

For an already trusted device on the LAN, the session can start without a new
code (current v1 behaviour). For internet, a per-session approval is required
unless the device is `trusted_unattended`.

### 6.3 Permissions UI and revocation

- Tray menu gets a **Devices** view that lists each device with: name, added
  date, last seen, trust state, and toggles for unattended, screen, files,
  system. This replaces the current list that only offers Revoke.
- Revoke removes the device record and public key, closes live sessions,
  deletes any pending grants, and stops relaying. "Revoke all" keeps working.
- Re-pairing the same phone creates a new device record (or rebinds after
  revocation); old records stay revoked, not silently reactivated.
- Lost-phone flow: user revokes in tray. No cloud account is required for
  revocation. If accounts are added later, sync is an extra, not the source of
  truth.

## 7. Migration plan (preserve working functionality)

Guiding rule: **no big-bang rewrite**. v1 LAN path, protocol and clients remain
shippable at every step. Each step is a separate milestone with its own flag,
tests and rollback.

| Step | Work | Compatibility / rollback | Exit criteria |
|---|---|---|---|
| 0. Baseline guards | Add Flutter job and Windows server job to CI; tag a v1 regression suite (pair, hello, ping, input routing, screen frame, file upload, auth failures). | None. | CI runs `flutter analyze`, `flutter test`; Windows job runs pytest on Windows. |
| 1. Behaviour-neutral server split | Split `ws_server.py` into transport/session/input/screen/file handlers without logic change. Add a single `Session` object around current per-connection state. | Same wire messages and close codes; all existing tests unchanged. | Line limit respected; all v1 tests pass; no diff in protocol. |
| 2. Device record + migration | Extend token record to a device record (id, name, public key nullable, permissions defaults, trust state `trusted_attended` on LAN plus a legacy-token auth marker). Read old `tokens.json`, write the new store atomically. Keep v1 token `hello`. | Old tokens still work; rollback keeps old file if new store is disabled. | Legacy token auth test; migration idempotent; revocation closes sessions. |
| 3. Permissions + input arbiter | Per-device permissions in the store; enforce in dispatch; single-controller policy behind a flag (default off for v1 LAN); release-all on session close; fix touchpad stale-down. | Flag off = current v1 behaviour. | Tests for permission denial, controller busy, release on drop/revoke. |
| 4. Service + interactive agent | Windows service owns config/tokens/listener/policy; agent owns capture/input/tray. Named pipe protocol; installer adds optional service install. | Keep current EXE mode as `--portable`/default until service passes tests. Agent restart reconnects to service. | Unattended PC with no tray still exposes status/trust; agent disconnect stops capture/input and releases keys; v1 LAN flow works. |
| 5. Device keys + v2 handshake | Phone generates key pair; server binds at pairing; v2 `hello_v2` challenge-response; v2 session grants with unattended absolute/idle limits, exact idle activity list and fresh auth on reconnect. Keep v1 handshake for legacy LAN clients; reject v1/legacy on internet with 4403; v2 client never downgrades. | v1 clients stay on v1 on LAN; v2 server accepts both on LAN; legacy tokens LAN-only. | Security tests: bad signature, replayed nonce, revoked key, key rotation, legacy rejected on internet, no silent downgrade. |
| 6. Rendezvous + byte relay | New small service (language to be decided; Python/aiohttp is consistent) that pairs PC and phone by ids and forwards opaque bytes. No TLS termination, no endpoint keys, no frame/version parsing. PC and phone connect outbound. End-to-end TLS unchanged. | LAN path untouched; relay disabled by default in config; self-hosted URL in settings. | Direct relay session from phone over cellular; relay sees no plaintext (marker test); v1/legacy rejected over relay; rate limits keyed by route/device and idle cleanup tested; kill switch works. |
| 7. Attended/unattended internet UX | Internet pairing code and approval code with TTL ≤ 120 s, single use, attempt cap, rate limits and cooldowns; trust-state toggles, permission UI, audit log, re-auth policy. | Unattended off by default. | Lost-phone revoke works within 2 s; attended and unattended flows pass threat-model tests; code expiry/reuse/lockout through relay tested. |
| 8. Direct upgrade and screen media | Optional direct connection only after its own ADR; then WebRTC/H.264 prototype and measurement; adopt only if it wins. | Relay/TLS remains fallback; JPEG stream remains. | Documented benchmark; no regression on LAN; dependency approved by human. |

### 7.1 What not to do

- Do not replace aiohttp/TLS with WebRTC for control just because it is newer.
- Do not store a second source of truth for device trust in a cloud account.
- Do not change the v1 `PROTOCOL.md` messages; add v2 messages/handshake.
- Do not remove the browser client or web `/pair`; mark it LAN-only.
- Do not ship the service split and a protocol version bump in the same change.
- Do not add a dependency without a measured need (`aiortc`, `pynput`
  replacements, key-management plugins, account SDKs).

## 8. Measurable acceptance criteria

Each target needs a measurement method and a build/device/network recorded in
`docs/PERF.md` or the roadmap. Numbers are initial targets to validate, not
promises; adjust only with measured evidence.

Direct-column numbers apply only if the R8 direct ADR is approved. Relay is the
v2.0 internet baseline.

### 8.1 Performance

| Metric | LAN target | Internet target (direct / relay) | How measured |
|---|---|---|---|
| Input-to-cursor latency (p95) | ≤ 50 ms | ≤ 150 ms direct, ≤ 250 ms relay | High-speed camera or timestamped loopback test on a real phone/PC |
| Touchpad move rate | ≥ 60 events/s sent, coalesced ≤ 8 ms server side | Same | Client counter + server timing log |
| RTT (ping pong, p95) | ≤ 20 ms idle on 5 GHz Wi-Fi | ≤ 100 ms direct, ≤ 200 ms relay | Protocol `ping`/`pong`, recorded per sample |
| Screen start latency | ≤ 1.5 s from `screen_start` to first frame | ≤ 3 s | Client timestamp log |
| Screen stream at 1080p, Balanced preset | ≥ 10 fps, CPU < 25% of PC (M7 was ~49% of one core at 0.5 scale), static desktop < 5% of one core | v2.0 JPEG-over-relay: ≥ 10 fps at the chosen quality with measured bitrate; the ≤ 4 Mbps H.264 target applies only if R9 adopts it | `PERF.md` method, 10-minute run, frame stats |
| Screen reconnect after Wi-Fi drop | ≤ 10 s to resume stream, no manual action | ≤ 15 s | Scripted network drop + client log |
| File transfer throughput | ≥ 80% of measured TLS/LAN throughput for a 500 MB file, hash verified | ≥ 80% of relay path throughput, CPU < 30% of one core | Timed upload, SHA-256 check |
| Memory stability | 30-minute stream: RSS growth < 10% after warm-up | Same | Process sampler every 1 s |

### 8.2 Reliability

- 30-minute stream soak with input mixed in: zero stuck buttons/keys, zero
  unhandled errors in server log, no frame backlog (send-buffer guard works).
- 8-hour unattended soak: idle sessions close at the inactivity timeout and
  re-authenticate/reconnect automatically when the client retries; no memory
  growth beyond target; no stuck input; agent restart recovers.
- Network transitions (Wi-Fi → cellular, LAN → hotspot, IP change): session
  re-authenticates and recovers within target without re-pairing.
- Relay outage: LAN path still works; client shows a clear error and retries
  with the existing backoff (1, 2, 4, 8, 10 s ±20%).
- Revocation of a live device closes its session within 2 s; "Revoke all"
  closes all.
- No state loss on upgrade: device records migrate idempotently; old tokens
  still work; rollback restores the previous store.
- Every protocol error has a test; pairing code, token, connected device count
  and close code reach error paths tested.

### 8.3 Security

- No plaintext traffic on any path; internet path is TLS 1.2+ (prefer 1.3)
  end-to-end through relay (and any approved direct path); relay cannot decrypt
  payload (verified by a test that inspects relay bytes for a known marker).
- Device authentication proves possession of the device private key; replayed
  nonces rejected; tokens and codes never logged (existing grep test extended).
  Legacy tokens work on LAN only; v1 handshakes and legacy tokens over the
  relay are rejected; a v2 client never silently downgrades.
- Attended internet pairing: wrong code lockout, code expiry (≤ 120 s), no
  unlimited retries, global rate limit, 5-minute cooldown; one code cannot be
  used twice; concurrent flows use independent codes; per-route/device limits
  work through the relay.
- Unattended access is off by default; enabling requires PC-side confirmation;
  turning it off closes live sessions immediately. Absolute and idle limits are
  enforced, heartbeats and `screen_ack` do not extend them, only accepted user
  activity resets idle, and expiry requires a fresh device-key handshake.
  Screen and input are refused when there is no active unlocked desktop.
- A revoked or unknown device is rejected before any input, screen or file
  action; unauthenticated sockets receive no data and close within 5 s.
- File safety: all `SECURITY.md` §12 cases still pass; add quota and
  free-disk tests; relay path enforces the same frame limits.
- Relay hardening: no TLS termination and no endpoint keys, per-session
  byte/rate limits, idle timeout, no payload logs, maximum concurrent relays,
  kill switch; abuse test with many half-open connections.
- CI runs dependency audit on both server and mobile lockfiles; no new
  dependency without a recorded ADR/approval.
- Threat-model checklist (`docs/THREAT-MODEL.md`) is executed for every
  affected milestone; residual risks are written down, not hidden.

### 8.4 Usability and release gates

- Pairing from QR on Android over LAN and pairing code over internet complete
  in under 30 s by a new user.
- Clean-machine installer test still passes; service install is optional and
  leaves user data intact on uninstall.
- Physical-device checks on Android (camera QR, background/foreground,
  orientation, wake lock) and Windows 10/11 remain manual release gates.
