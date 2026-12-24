# PocketDesk audit — current repository (December 2026)

Scope: Flutter Android app, Python Windows server (service, interactive agent,
tray and hotkey), wire protocol, security controls, packaging and tests.
Evidence: source files in this repository on branch `version-0.1` (with the
uncommitted layout refactor in `mobile/lib/features/`). No feature code was
changed by this audit.

This document answers tasks 1 and 2 of the next-phase review: what exists, what
is reusable, what is weak, and what is at risk when the product moves from LAN
only to LAN + internet.

---

## 1. What exists today

### 1.1 Server (Windows)

| Area | Implementation | State |
|---|---|---|
| Entry point | `server/src/pocketdesk/__main__.py`: loads settings, logging, starts `PocketDeskServer`, tray, panic hotkey | Single process, console or frozen EXE |
| Composition | `app.py`: TLS material, token store, pairing, WS server, aiohttp app, mDNS, QR image | Clear wiring, one process owns all state |
| Transport | `transport/http_server.py` (HTTPS web client, `POST /pair`, `GET /ws`), `transport/ws_server.py` (835 lines) | One TLS port, one aiohttp app |
| Auth | `auth/pairing.py` (6-digit one-time code), `auth/tokens.py` (hashed 256-bit bearer tokens), `auth/tls.py` (EC P-256 self-signed cert, SAN, SHA-256 fingerprint) | Works for LAN pairing |
| Protocol | `protocol/messages.py` (strict pydantic v2, discriminated union), `protocol/codec.py` (0x01 screen frame, 0x02 file chunk) | Matches `PROTOCOL.md` v1 |
| Input | `input/mouse.py` (`pynput`), `input/keyboard.py` (key allowlist + Windows `SendInput` Unicode text), `input/media.py`, `input/coalesce.py`, `input/factory.py` | Typed interfaces with fakes; Windows only |
| Screen | `screen/capture.py` (`mss` + Pillow JPEG), `screen/cursor.py` (Win32 cursor compositing, secure-desktop check), `screen/idle.py` (64×36 signature + cursor tracking), `screen/streamer.py` (fps/quality/scale, ack-lag adaptation, drop on send-buffer full) | M8 cursor and idle pieces are present |
| Files | `files/transfer.py`: sanitizer, temporary `.part` file, SHA-256, hard-link collision-safe rename, executable rejection, size and concurrency limits | Phone → PC only |
| Discovery | `transport/discovery.py` (`zeroconf`, `_pocketdesk._tcp`, IPv4 only) | LAN only, optional |
| PC UI | `ui/tray.py` (`pystray` icon, states, device menu, pause/revoke, notifications), `ui/qr.py` | Tray runs in the same process as capture and input |
| Local security helpers | `network.py` (LAN source ranges, LAN address enumeration), `fs_security.py` (0600 / Windows owner ACL via `icacls`) | Applied to TLS key/cert and token store |
| Packaging | `packaging/` (PyInstaller one-file, Inno Setup, firewall rule) | Windows x64, unsigned |

### 1.2 Client (Flutter Android, plus browser fallback)

| Area | Implementation | State |
|---|---|---|
| Core client | `mobile/lib/core/client.dart` (`DeskClient`): pinned `HttpClient`, WebSocket, hello, ping/RTT, reconnect with jittered backoff, streams for frames/info/file events/server errors | One paired PC per install |
| Pinning | `core/pinning.dart`: SHA-256 of DER cert, strict match before HTTP/WS | Stronger than browser flow |
| Pairing | `core/pairing.dart` (`POST /pair` over pinned HTTPS), `features/connect/connect_screen.dart` (QR scan, manual host/code/fingerprint, mDNS list) | mDNS fills address only; code + fingerprint still required |
| Storage | `core/storage.dart` (`flutter_secure_storage`); one JSON blob of credentials | Good, single record |
| State | `state/connection.dart`, `state/settings.dart`, `state/providers.dart` (Riverpod) | Simple, readable |
| Features | `features/touchpad` (surface + scroll rail), `features/keyboard` (queued text/key/hotkey, sticky modifiers), `features/screen` (Control/View, drag, keys, landscape fullscreen, paced input), `features/media`, `features/files`, `features/settings` | Flutter has the M8 features that the browser still lacks |
| Browser client | `server/web/*.js`, ~1.7k lines, pairing + touchpad + keyboard + screen tap + media + file upload, token in `localStorage` | Explicit asset whitelist, CSP header; M8 parity deferred |

### 1.3 Tests and CI

- Server: `pytest` suites for protocol, auth, WS, input, screen, media, files,
  rate limits, tray, security fixes, config, packaging. Fakes and injectable
  clock keep tests away from the real pointer.
- Mobile: 20 tests in `mobile/test/` covering protocol framing, pinning, QR
  payload/credentials, settings, scroll rail, screen reconnect/error states,
  keyboard ordering/offline reset.
- CI (`.github/workflows/ci.yml`): server job only on `ubuntu-latest`
  (`ruff`, `mypy`, `node --check` for web JS, `pytest`, `pip-audit`).
  **No Flutter job, no Windows job, no packaging job.**

---

## 2. Reusable components

These pieces are sound and should be extended, not rewritten:

1. **Message validation and codec** (`protocol/messages.py`, `codec.py`). Strict,
   typed, bounded, with a clean `ProtocolError` mapping. Extend for new message
   types and versions.
2. **Injector interfaces and fakes** (`input/base.py`). This is the right seam
   for input arbitration, tests and the future agent process.
3. **TLS material + fingerprint pinning** (`auth/tls.py`, `core/pinning.dart`).
   Keep for LAN and as the inner end-to-end TLS layer through a relay.
4. **Pairing anti-abuse logic** (`auth/pairing.py`): TTL, per-code attempts,
   per-IP lockout, global rate limit. The store must become multi-pairing for
   attended internet sessions, but the counters are reusable.
5. **Hashed token store with revoke hook** (`auth/tokens.py`). Hashing, atomic
   save, throttled `last_seen`, live-socket close on revoke. Generalize to a
   device record with public keys and permissions.
6. **File safety** (`files/transfer.py`). Sanitizer and collision-safe
   finalize are well tested. Keep the security rules; change the transfer
   scheduling, not the sanitizer.
7. **Screen source seam** (`screen/capture.py` `ScreenSource`, `RawCapture`,
   `CapturedFrame`). Add a shared capture pipeline behind this interface;
   keep the existing `MssScreen`.
8. **Cursor compositing and secure-desktop guard** (`screen/cursor.py`). Keep.
9. **Adaptive send loop** (`screen/streamer.py`). The ack-lag logic, buffer
   skip and idle cadence are useful for a per-session stream; split capture from
   transport and add codec selection later.
10. **Flutter core state and reconnect** (`core/client.dart`,
    `state/connection.dart`). Keep, then add session/consent state on top.
11. **Packaging and smoke process** (`packaging/`, `PACKAGING.md`). The installer
    already creates one private firewall rule, preserves user data and ships a
    packaged smoke. Extend for the service + agent split.

---

## 3. Architectural weaknesses and technical risks

### 3.1 Identity, authentication, trust

| Finding | Evidence | Risk for the new vision |
|---|---|---|
| Identity is a long-lived, non-expiring bearer token per device. No device key, no session token, no expiry or rotation. | `auth/tokens.py` `issue()` creates `token_urlsafe(32)` and stores only its hash; `ws_server.py` `_hello()` checks only the token. | A stolen token gives full control forever until manual revoke. There is no way to prove "this is the same phone" after a reinstall, and no basis for unattended policy. |
| Every paired device gets full control (input, screen, files, and system when enabled). No per-device permission profile. | `hello_ok.caps` is server-wide; `_dispatch` checks only global capabilities. | Unattended devices cannot be limited to e.g. file upload or view-only. One compromised device can type and click everything. |
| `hello.device` is accepted without matching the stored device name. | `messages.py` `Hello`; `ws_server.py` `_hello()` uses `record.device` for the tray, ignoring the hello name. | Display name in the tray comes from the store (good), but a client cannot update or verify its own label. Minor, but the field is misleading. |
| One pairing code at a time process-wide. | `auth/pairing.py` holds a single `_code`. `current_code()` regenerates it on expiry and `reset()` replaces it. | Two attended pairing flows at once (e.g. one LAN, one internet) invalidate each other. |
| Web client stores the bearer token in `localStorage` and the fingerprint check is an honor-system checkbox. | `server/web/app.js`; `SECURITY.md` §2/§3. | Acceptable as a LAN convenience; not acceptable as an internet access path. |
| Pairing trust is all-or-nothing: once paired, the PC cannot ask again for a session. | No consent/approval message exists in `PROTOCOL.md` v1. | Attended internet access needs per-session approval or an explicit "allow this device" step. |
| Revocation exists in the tray only. There is no PC list of trusted devices with permissions, and no "last used from" or login approval UI. | `ui/tray.py` `Devices` submenu has Disconnect/Revoke; `app.py` has `set_allow_system_actions` only. | Unattended owners need a clear, auditable trust list. |

### 3.2 Sessions and concurrency

| Finding | Evidence | Risk |
|---|---|---|
| No session object. Connection state is local variables in `WebSocketServer.handle` plus per-connection `_Client`, `_ScreenState`, `_FileState`. | `transport/ws_server.py`. | Hard to add transport profiles, multi-transport sessions, policy, audit and session expiry. |
| Every connected client may inject input at once. Held buttons/keys are tracked per connection, but the OS state is shared. | `held_buttons` / `held_keys` sets per handler; `injectors.mouse.down()` is global. | Two clients can conflict; releasing a button on one can affect a drag from the other. No "who is in control" rule. |
| A single event loop, one process; `ws_server.py` is 835 lines and mixes auth, routing, screen lifecycle, pointer state and file lifecycle. | File length check. | Adding a service/agent split and new transports inside this file would make it fragile. A behaviour-neutral split is needed first. |
| Screen streaming starts one `ScreenStreamer` per connection, each with its own `ThreadPoolExecutor` and its own capture. | `streamer.py`; `ws_server.py` `_start_screen`. | Two viewers on the same monitor duplicate capture and JPEG cost. Measured streaming cost is ~49% of one core at 15 fps/0.5/60 (`PERF.md`). |
| No PC-side session expiry or idle disconnect policy. A client can stay connected indefinitely if it keeps sending ping. | `ws_server.py` only has the 15 s traffic idle timeout. | Unattended sessions need a re-auth or lock policy; stale sockets stay trusted. |
| Server config changes (e.g. system actions) change global caps for all sessions. | `app.py` `set_allow_system_actions()` calls `set_capability`. | No per-device gating. |

### 3.3 Transport and network boundary

| Finding | Evidence | Risk |
|---|---|---|
| Network policy is hard LAN-only: both HTTP middleware and WS handler reject non-private source IPs. | `network.py` `is_lan_address`, `http_server.py`, `ws_server.py`. | Internet access cannot pass today without a VPN or a new transport path. This is by design and must stay for LAN. |
| TLS certificate is tied to the current private IP list; it is regenerated at next start when addresses change. | `auth/tls.py` `load_or_create` compares SAN set to `private_addresses()`. | Any IP change (DHCP, new network, internet egress) invalidates pins and forces re-pair. Not workable for mobile devices that roam. |
| Certificate is self-signed, 10 years, one per PC, no rotation, no server identity key separate from the cert. | `auth/tls.py`. | Server identity is the cert fingerprint only. No signing of pairing/approval records, no key rotation story. |
| mDNS advertises IPv4 only; discovery is optional and purely advisory. | `transport/discovery.py` packs only IPv4. | Fine for LAN, useless for internet. |
| No rendezvous, signaling, relay, STUN or TURN code exists anywhere in the repo. | No matching files or dependencies. | Internet connectivity requires new infrastructure or a manual port-forward/VPN path. Honest statement: this is not a small protocol patch. |
| Transport frame guard is 1 MiB; app caps are 64 KiB text, 65,536 B file chunk, 512 KiB JPEG. | `ws_server.py`, `codec.py`. | Good bounds. A relay must enforce similar per-session limits to avoid amplification. |
| Relay trust is undefined. If a relay terminates TLS it can read all input and screen data. | Design gap. | Must relay bytes and keep TLS end-to-end, or use WebRTC DTLS with authenticated fingerprints. |

### 3.4 Input

| Finding | Evidence | Risk |
|---|---|---|
| Input requires the interactive Windows desktop; the packaged server is a tray app started by the user or by the optional Startup shortcut. | `input/factory.py`, `input/keyboard.py` (`SendInput`), `packaging/pocketdesk.iss` (per-machine install, admin, optional common Startup shortcut). | A Windows service runs in session 0 and cannot capture the desktop or send input. Unattended use needs a service + interactive agent split. |
| No input arbitration between sessions (see 3.2). | `ws_server.py`. | Stuck or competing input. A single "owner" session default is safer for remote desktop. |
| Pointer state on the Flutter touchpad can stay `_down` if the socket drops mid-drag. | `touchpad_screen.dart` sends `up` on dispose/next gesture, not on connection change. Server releases OS buttons on disconnect. | The next connection can receive an `up` with no `down`; the server ignores it today, but the client state is stale. Fix when sessions are refactored. |
| Panic hotkey is registered in the same process; pause state is memory-only. | `input/hotkeys.py`, `app.py` `paused`. | A restart clears pause. A service/agent split must define which process owns panic and must persist or clearly show pause. |
| No clipboard sync, no PC→phone transfer. Elevated/UAC, lock screen and secure desktop input are required product features implemented through the service/agent path (state detection, LocalSystem access check, input-desktop switch, authenticated IPC, automatic LocalSystem agent launch, ACL-restricted named pipe with token loopback fallback). | Implemented; real Windows verification still open. | Clipboard and PC→phone transfer stay deferred (M9/M10). Secure desktop support needs real Windows 10/11 verification. |

### 3.5 Screen capture and encoding

| Finding | Evidence | Risk |
|---|---|---|
| JPEG only; max 512 KiB per frame; no video codec, no audio. | `codec.py`, `streamer.py`. | LAN-quality at 0.5 scale; costly over internet (bandwidth and loss sensitivity). |
| Capture and encode happen per streamer thread; `mss` handle is thread-local. | `capture.py`, `streamer.py`. | Duplicate work with multiple viewers; no shared frame source. |
| Adaptive quality is ack-lag based only (drop quality by 10, cap 10 fps; recover after 3 s). | `streamer.py` `_adapt`. | No packet-loss/RTT model, no bitrate target, no playout/latency control. |
| Idle detection and cursor compositing are implemented but `PERF.md` still has M7 numbers; M8 perf targets are unverified. | `idle.py`, `cursor.py`, `ROADMAP.md`, `PERF.md`. | Static-desktop CPU target (<5%) is not yet proven. |
| DPI awareness is process-global via `SetProcessDpiAwareness(2)`. | `cursor.py`. | Mixing capture with unrelated code in one process is fragile; another reason for a dedicated agent process. |
| Flutter screen F9/F10 work is partial: no loupe, presets, stats, wake lock, background pause/auto-resume, per-device settings. | `ROADMAP.md`, `SCREEN` files. | Must be finished or explicitly deferred before "Remote Desktop" is called complete. |

### 3.6 File transfer

| Finding | Evidence | Risk |
|---|---|---|
| Phone → PC only; no resume; chunks 32 KiB from Flutter, written via `asyncio.to_thread` per chunk. | `files/transfer.py`, `core/uploader.dart`, `ws_server.py`. | Per-chunk thread hops and no client backpressure in Flutter; large uploads over internet will be slow and can build a queue in app memory. |
| Quota is per connection: 2 concurrent transfers and 2 GiB per file; no disk-free check or total quota. | `files/transfer.py`, `ws_server.py` per-connection `_FileState`. | Several paired clients (or a compromised token) can fill the disk. |
| No PC → phone transfer and no user-selectable destination. | Code and `FEATURES.md`. | Product gap, not a defect. |
| Executable blocking is extension-only (`.exe .bat .cmd .ps1 .msi .scr`). | `transfer.py`. | Fine as a speed bump; do not treat it as malware protection. |

### 3.7 Client, UI and platform

| Finding | Evidence | Risk |
|---|---|---|
| One paired PC per install; credentials are a single secure-storage record. | `core/storage.dart`, `models.dart`. | Multi-PC and per-device settings need a store migration. |
| No release signing for Android; debug signing is used for release builds; iOS build unverified. | `android/app/build.gradle.kts`, `ROADMAP.md`. | Release gate, not an architecture blocker. |
| CI does not build or test the Flutter app or Windows-specific code. | `.github/workflows/ci.yml`. | Regressions in the primary client and Windows capture/input can merge unseen. |
| `pyautogui` is declared in `server/pyproject.toml` but not referenced in source. `material_ui` appears in the Flutter app imports and pubspec while the architecture doc lists Flutter/`material`. | Code search. | Unused dependency and doc drift; small but worth a cleanup ticket. |
| Web client lacks M8 parity and remains a secondary client. | `ROADMAP.md`, `USER_GUIDE.md`. | Acceptable; do not let web drag the architecture. |

### 3.8 Documentation and test gaps

- `PROTOCOL.md` and `SECURITY.md` describe v1 accurately, but there is no
  identity model, session model, consent model or internet threat model.
- No fuzzing or property tests for message parsing and file sanitizer beyond
  fixed cases.
- No automated test for certificate regeneration on IP change, or for relay
  behaviour (none exists yet).
- No load test with many connections, concurrent streams, or slow receivers.
- No 30-minute soak test evidence in the repo (manual checklist only).

---

## 4. Conclusions

1. The LAN product is in good shape: the security foundations (TLS pinning,
   one-time pairing, hashed tokens, strict validation, rate limits, file
   sanitizer, bounded frames) are real and tested. Do not replace them.
2. The main gaps for the new vision are structural, not cosmetic:
   - no device identity beyond a bearer token;
   - no session object or permission model;
   - no PC process split for unattended use;
   - no internet transport, rendezvous, relay or NAT traversal;
   - no video codec for internet screen streaming;
   - no CI coverage for Flutter or Windows.
3. The right sequence is: freeze v1 LAN behaviour → extract sessions, device
   records and an input arbiter inside the current server → split
   service/agent → add device keys and v2 handshake → add relay as the
   internet path → add attended/unattended UX → evaluate optional direct
   connection and WebRTC/H.264 only after measurement. Each step must keep v1
   working.

---

## 5. Decisions and refinements

Code review confirms these constraints: LAN v1 uses a bearer token, one active
pairing code, an IP-bound self-signed certificate, and a private-source filter.
There is no session object, pairing approval, service split, relay or direct
transport. The approved direction keeps v1 unchanged and aligns the direct-path
and unattended-session rules across the design docs. Detail rules for relay
opacity, idle activity, pairing codes, host identity verification and
downgrade prevention are approved and recorded in `docs/PROTOCOL-V2.md` and the
ADRs (0001–0008 are accepted). Open decisions are listed at the end of
`docs/ROADMAP-REMOTE.md`.

1. **Internet infrastructure ownership:** Build a small self-hostable
   rendezvous + byte relay as the v2.0 internet path. Do not make
   port-forward/VPN the product path. Relay/TLS is the only internet path for
   v2.0; direct connection is optional after R8 and needs its own ADR. No
   hosted service or paid TURN without a named owner and cost approval. The
   relay carries opaque end-to-end TLS bytes: it never terminates TLS and
   holds no endpoint private keys, server identity key, pairing codes or
   session keys.
2. **Accounts vs device pairing:** No user accounts in v2.0. The PC device list
   is the source of trust. A lost phone is revoked on the PC; a wiped phone
   must re-pair. Host identity verification is independent of the relay: the
   phone pins the PC identity key and verifies the server signature; a relay
   match never proves identity.
3. **Unattended policy (approved):** No lock-screen/UAC control. Screen and
   input require an active unlocked Windows user session. Unattended sessions
   have both an absolute expiry (initial default 7 days) and an inactivity
   timeout (initial default 900 s; `ping`/`pong` excluded), both configurable
   on the PC and not disabled for unattended. Turning unattended off closes
   live sessions. Reconnect re-authenticates; no person at the PC is needed
   while the device stays `trusted_unattended`.
4. **Idle activity (approved):** Only accepted client input, screen-control,
   file-chunk and control-request messages reset idle (`PROTOCOL-V2.md`
   §4.1.1). `ping`/`pong`, `screen_ack`, server pushes and rejected messages
   do not. The approved 900 s passive-viewer timeout applies in v2.0.
5. **Attended approval UX (approved):** Use a 6-digit code on the PC that the
   phone enters first. Add tray Accept/Reject later. Codes have 120 s TTL
   (default and maximum), single use, a 5-attempt burn, a 5-minute lockout
   after 5 failures in 5 minutes, and layered rate limits (per flow,
   per-route/device and 20 requests/min per PC globally) so one source cannot
   exhaust the global limit; each flow has its own code.
6. **Screen transport target:** TLS WebSocket + JPEG for v2.0 internet.
   Evaluate WebRTC/H.264 later after measurements and dependency approval.
7. **Relay costs:** Start with a self-hosted byte relay only. No paid TURN
   provider without later approval; TURN is relevant only if WebRTC is
   adopted.
8. **Windows service installation:** Install the Windows service only as an
   opt-in installer task; the current installer is per-machine and requires
   admin. Keep the portable single-process EXE supported for users who do not
   install the service. Unattended is separately opt-in per device and off by
   default.
9. **Protocol versioning (approved):** Keep v1 LAN unchanged. Use the v2
   handshake for new identity, session and internet flows; the server accepts
   both; legacy bearer tokens are LAN-only. A legacy token used through
   `hello_v2` gets the least-privilege v2 permission set (system, download and
   unattended off); a v1 `hello` session keeps v1 behaviour. Internet profiles
   reject v1 handshakes and legacy tokens with close 4403. A v2 client with a
   device key never falls back silently to v1 or a token. The relay cannot
   change the version or auth mode because it cannot read the TLS payload.
10. **Cryptography (approved):** Evaluate crypto and key-storage dependencies
   before adoption and record the choice. Never implement custom
   cryptography. Use the platform TLS stack and vetted libraries.
11. **Deferral (approved):** Direct connectivity is deferred to R8; WebRTC,
   H.264 and TURN are deferred to R9, each with its own ADR and dependency
   approval.

Still open (no decision made here): relay hosting provider, domain, owner and
bandwidth budget; the chosen crypto/key-storage dependency after evaluation;
R8 direct ADR; R9 WebRTC/H.264/TURN costs; signature test vectors and the
rendezvous/relay wire API spec. See `docs/ROADMAP-REMOTE.md` §Decisions.""

Fine-grained rules are in `PROTOCOL-V2.md` §2.1 (relay opacity), §3.3
(downgrade prevention), §4.1.1 (idle activity) and §5.1 (pairing codes).
