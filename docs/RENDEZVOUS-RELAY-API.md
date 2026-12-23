# Rendezvous + byte relay API spec (R6)

Status: **implementation aligned with the approved R6 hardening decisions.
Hosting is not approved or selected.** The self-hostable prototype in
`server/src/pocketdesk/relay/` implements this contract. The hosted
two-network check and the operator decisions in §10 remain open.

The relay forwards opaque TLS bytes between a phone and a PC. It never
terminates inner TLS and never holds endpoint identity keys, device keys,
pairing codes or session keys. See `docs/adr/0003-internet-transport.md` and
`docs/PROTOCOL-V2.md` §2.1.

## 1. Terms

| Term | Meaning |
|---|---|
| Rendezvous | HTTP endpoints `/register` and `/match` that issue signed short-lived tokens. |
| Relay | WebSocket endpoints `/relay/pc` and `/relay/phone` that pair one phone with one PC and copy binary frames. |
| `route_id` | Stable public routing name derived from the PC server identity key. Not a secret. |
| `device_id` | Public id of a paired phone (optional in API calls). Not a secret. |
| Token | Signed, short-lived, route-bound and role-bound value (`pc_token` or `session_token`). |
| Rendezvous key | Ed25519 key held by the relay service that signs tokens. |

## 2. Transport and trust boundary

- All HTTP and WebSocket traffic to a public relay uses HTTPS/WSS. The
  service rejects plain HTTP with `400 {"error":"tls_required"}` and closes
  plain WebSocket upgrades with **4413 `tls required`** when `require_tls` is
  on (the default).
- Plain HTTP is accepted only when `require_tls=False`, for local tests or a
  private-network development relay. The PC and Flutter clients reject
  `http://`/`ws://` relay URLs for public hosts; plain URLs are allowed only
  for loopback or private addresses (development).
- `public_url` must be `https://...` when TLS is required. Responses build
  relay URLs from `public_url` or the local listening socket address. The
  unchecked `Host` header is never used.
- A reverse proxy can terminate outer TLS only when the operator sets
  `trust_proxy_headers=True`; then `X-Forwarded-Proto: https` is trusted.
  Never enable that option when clients can reach the relay directly.
- The **inner** TLS session stays between phone and PC through the relay.
  Only the endpoints hold its keys and the PC server identity key. The relay
  copies WebSocket binary frames unchanged and never reads inner frames or
  protocol versions.
- Host identity is checked by the phone through the pinned PC server identity
  key in the v2 handshake. A relay match or token never proves host identity.
- A relay connection never starts a PocketDesk session by itself.

## 3. Stable route id

`route_id = "r_" + first 128 bits of SHA-256("pocketdesk-route-v1" ||
server_identity_public_key)` in lowercase hex. It is 34 characters:
`r_` plus 32 hex digits.

- The PC server identity key lives in `<config_dir>/server_identity.key` and
  survives PC restarts, so `route_id` stays the same after a PC restart.
- Losing or rotating that key changes `route_id` and forces a re-pair; the
  phone also rejects the changed identity with close **4426**.
- The relay does not store route records from `/register`; a route exists in
  memory only while at least one PC `/relay/pc` socket is attached. After a
  relay restart the PC client registers and reattaches with the same
  `route_id`.
- The phone receives the stable `route_id` in the LAN `/pair` response and
  stores it with its credentials.

## 4. Signed tokens and registration proof

### 4.1 Token format

- Token text: `pd1.<base64url(payload_json)>.<base64url(signature)>`.
- `payload_json` is UTF-8 JSON with sorted keys and no spaces. `signature` is
  Ed25519 over the ASCII signing input `pd1.<base64url(payload_json)>`.
- Base64url is unpadded; the parser also accepts standard base64 and padded
  input. Signature and public-key checks use the vetted `cryptography`
  library. No custom cipher or signature code.
- Claims: `typ` (`"pc"` or `"relay"`), `route_id`, `iat`, `exp`, `jti`
  (random 128-bit id) and optional `device_id`.
- `pc_token` is valid for 300 s and binds role `pc`, route and `jti`;
  `session_token` is valid for 60 s and binds role `relay`, route and `jti`.
- Tokens are signed, not encrypted. They never contain pairing codes, device
  keys or payload.
- Every token is single-use. `jti` values are kept in a bounded replay cache
  until expiry; reuse gets **4401 `token_reused`**. Expired tokens get
  **4401 `token_expired`**; a token used on the wrong endpoint role gets
  **4401 `invalid_role`**. Live entries are never evicted for capacity. If the
  cache is full, a new token attachment closes with **4413
  `replay_cache_full`**. An actual reuse still closes with **4401
  `token_reused`**; the two errors are distinct.
- The relay service generates an Ed25519 signing key when no key is supplied.
  A hosted deployment must supply and protect a persistent key (decision in
  §10). The PC client can pin the relay public key and verify `pc_token`;
  the Flutter client currently relies on the relay to verify tokens and on
  the pinned PC identity for host trust. Distributing a pinned relay signing
  key to the Flutter app is still open (§11).

### 4.2 PC registration proof

Registration proves possession of the PC server identity key:

```
signing input = "pocketdesk-register-v1\n" +
                route_id + "\n" + nonce + "\n" + timestamp
```

The signature is Ed25519 by the server identity private key; `route_id` is
recomputed from `server_identity` and must match; `fingerprint` must equal
SHA-256 of the public key; `timestamp` must be within ±300 s. A nonce is
single-use until its signed timestamp can no longer pass validation
(`timestamp + 300 s`, with a one-second pruning margin). This retains a nonce
accepted with a future timestamp throughout its full validity window. Live
entries are never evicted for capacity. A full cache returns **503
`replay_cache_full`** for a new registration; actual reuse returns **401
`replayed_nonce`**.

## 5. HTTP API

Base URL is HTTPS in a public deployment. Request bodies are JSON objects,
UTF-8, maximum 16 KiB (`413 payload_too_large`). Errors return
`{"error":"<code>"}`. Logs and errors never include tokens, signatures or
pairing codes.

### 5.1 `POST /register`

```json
{
  "v": 1,
  "route_id": "r_<32 hex>",
  "server_identity": "<base64url 32-byte Ed25519 public key>",
  "fingerprint": "<64 hex sha256>",
  "device_id": "<optional display id, max 128 chars>",
  "nonce": "<16-64 base64url chars>",
  "timestamp": 1767225600,
  "signature": "<base64url Ed25519 signature>"
}
```

Response `200`:
```json
{
  "route_id": "r_<32 hex>",
  "pc_token": "pd1.<payload>.<sig>",
  "pc_relay_url": "wss://relay.example.invalid/relay/pc",
  "expires_at": 1767225900
}
```

Errors: `400 bad_json`, `401 bad_signature` / `stale_timestamp` /
`replayed_nonce`, `403 bad_route` (wrong derived id or fingerprint),
`400 tls_required` for plain HTTP, `413 payload_too_large`,
`429 rate_limited`, `503 relay_killed` / `replay_cache_full`.

### 5.2 `POST /match`

```json
{"route_id": "r_<32 hex>", "device_id": "<optional, max 128 chars>"}
```

Rules:
- Matching requires a live attached PC socket for the route. If none is
  attached, return `404 unknown_route`. There is no wait queue or route
  lease for an offline PC; the phone retries.
- No pairing code, approval code, token or typed text is sent to `/match`.
  Those travel only inside inner TLS.
- Rate limits are keyed on source IP, route id, optional device id and a
  global bucket.

Response `200`:
```json
{
  "session_token": "pd1.<payload>.<sig>",
  "relay_url": "wss://relay.example.invalid/relay/phone",
  "expires_at": 1767225660
}
```

Errors: `400 bad_json`, `404 unknown_route`, `400 tls_required`,
`413 payload_too_large`, `429 rate_limited`, `503 relay_killed`.

### 5.3 `GET /relay/pc` and `GET /relay/phone`

- WebSocket upgrades over TLS. The only accepted URL form has no query
  string; any query string (including old `?token=` / `?role=`) gets
  **4401 `header auth required`**.
- Auth: `Authorization: Bearer <pc_token>` on `/relay/pc` and
  `Authorization: Bearer <session_token>` on `/relay/phone`. Missing or bad
  header gets **4401**; the wrong token kind gets **4401 `invalid_role`**.
- The legacy `/relay?token=...&role=...` endpoint does not exist.

Relay behaviour:
1. **PC attach:** verify token, single-use `jti`, role and route. If an idle
   PC socket already exists for the same route, it is closed with
   **4413 `replaced`** and the new socket takes its place. This cleans stale
   sockets after a PC restart. The PC socket then waits, reading for close,
   until a phone attaches. An idle PC socket with no frames for the idle
   timeout is closed with **4413 `idle timeout`** and releases its route slot.
2. **Phone attach:** verify token and single-use `jti`. Pop the route's idle
   PC socket under a lock. No PC of the same route can race with another
   phone: the second phone gets **4404 `pc offline`**. Check global and
   per-PC relay caps before pairing.
3. **Pair and forward:** forward **binary WebSocket frames only**, unchanged,
   both directions, with idle, size, frame-rate, byte-rate, total-byte and
   slow-receiver send-timeout limits. Text
   frames or other frame kinds close both sides with **4409 `binary frames
   only`**. One WebSocket pair carries one inner TLS connection.
4. **End and cleanup:** when either side closes or a limit is hit, close both
   sockets, release the relay counters, close the phone handler and make the
   PC client reconnect. The PC relay client re-registers after a session ends
   so the next phone can match.
5. **Several concurrent relays for one PC:** each relay uses a separate PC
   WebSocket and fresh registration token. The current PC relay client opens
   one socket at a time; `max_relays_per_pc` is enforced by the service for
   clients that open more.

Relay close codes:

| Code | Meaning |
|---|---|
| 4401 | Missing/invalid/expired/reused token, wrong role, old query auth, or route missing on phone attach. |
| 4404 | PC offline (no live PC socket for the route). |
| 4409 | Frame exceeds the 1 MiB transport guard, or a non-binary frame was sent. |
| 4413 | Frame/byte/rate/session cap, idle timeout, slow-receiver send timeout, global/per-PC cap, too many PC sockets, TLS required, kill switch, replay cache full, or idle PC socket replaced. |

## 6. Limits and bounded state

Implemented defaults (configuration values; hosted limits still need owner
approval):

| Limit | Default | Notes |
|---|---|---|
| Register rate | 20/min per source IP + 120/min global | 429 `rate_limited`; a rejected source does not consume the global bucket. |
| Match rate | 20/min per source IP + 10/min per route + 120/min global | Counted before route lookup so scanning is bounded. |
| Max body | 16 KiB | 413 `payload_too_large`. |
| Max relay frame | 1 MiB | Larger frames close 4409. Endpoints also enforce protocol caps. |
| Max bytes per second | 5 MB/s | 1 s sliding window, shared across both directions. |
| Max frames per second | 1000 | 1 s sliding window, shared across both directions; close 4413. |
| Max session bytes | 600,000,000 | R10 default; shared across both directions; close 4413. Configurable by the operator. |
| Idle timeout | 30 s | No traffic in either direction, including idle PC sockets; close 4413. |
| Send timeout | min(idle, 10 s) | One peer write that cannot drain closes the pair with 4413 `send timeout`. |
| Max relays total | 100 | Close 4413. |
| Max relays per PC | 4 | Counted while relays are active; close 4413. |
| Max PC sockets | 500 | Idle plus active PC sockets; close 4413. |
| `pc_token` / `session_token` TTL | 300 s / 60 s | Single-use `jti`. |
| Rate-limit keys | 4096 | Oldest key evicted; state stays bounded. |
| Replay cache entries | 4096 | Live entries expire at token `exp` and are never evicted. A full cache closes new attachments with 4413 `replay_cache_full`. |
| Nonce cache entries | 4096 | Retained until the signed timestamp + 300 s validity boundary. A full cache returns 503 `replay_cache_full` for new registrations. |

### 6.1 Relay session upload limit after R10

The relay session cap and `Settings.relay_session_max_bytes` are both
`600,000,000` bytes by default after R10. An internet/relay session **rejects
`file_begin` early with `error: too_large`** when `size` is above this value,
instead of failing mid-upload at the relay. The cap covers all traffic in one
relay session (control, screen, TLS overhead and file bytes), so the usable
file size is lower when other traffic shares the session. Operators must keep
the relay and PC settings consistent and raise them only with capacity and
quota approval. LAN v1 file uploads keep the existing 2 GiB setting.

## 7. Security and logging rules

- No payload, inner TLS, frame, pairing/approval code, device key, typed text
  or file content is logged by the relay.
- Allowed metadata: route id, token `jti`, role, source IP, timestamps, byte
  counts, close code/reason and cap hits.
- Tokens appear only in the `Authorization` header, never in URLs, responses
  or errors. Registration signatures and public keys are not secrets.
- Replay protection: registration nonce cache and single-use token `jti`.
- Route hijack: a spoofed PC cannot register a route without the server
  identity private key; even a successful relay match cannot pass inner TLS
  or the pinned host identity.
- Kill switch: `RelayService.kill()` stops `/register` and `/match` with 503
  and closes idle PC sockets and active pairs with 4413. A hosted remote
  admin control for the kill switch is still an operator decision (§10).
- Threat-model mapping: T-03/T-04 host pin and relay swap; T-13 no plaintext
  at relay; T-14 authenticated registration, signed tokens, bounded state,
  rate limits and kill switch; T-15 no PC inbound listener; T-16 size,
  frame-rate and byte caps, slow-receiver timeout and binary-only tunnel;
  T-17 no downgrade because inner TLS is opaque.

## 8. Client and server behaviour outside the relay

- PC: relay failure leaves LAN v1/v2 working. `RelayClient` retries
  registration and attach in the background with backoff (`1 s` doubling to
  `10 s`), re-registers after a relay restart or session end, verifies the
  returned `route_id` matches its derived id, optionally verifies `pc_token`
  when a pinned relay key is configured, and never logs tokens. The local
  bridge listener stays loopback-only TLS and marks traffic `internet`.
- Phone: v2 device-key sessions only over the relay; no v1 or legacy token
  fallback. `RelayBridge` sends the `session_token` in the authorization
  header, requires HTTPS/WSS for public hosts, times out matching and socket
  setup in 5 s, and enforces binary-only frames. A failed relay attempt falls
  back to the LAN endpoint for that attempt only; the next reconnect tries
  the relay again, so a temporary outage does not disable relay forever.
- Flutter test `relay_retry_test.dart` checks the second relay attempt after
  a LAN reconnect.
- Live revoke closes the session inside inner TLS; the relay only sees the
  socket close.

## 9. Test coverage (implemented)

- `server/tests/test_relay.py`: forwarding, bad token, disconnect
  propagation, concurrent sessions.
- `server/tests/test_relay_hardening.py`: oversized frame, idle timeout
  (including idle PC socket), frame-rate cap, slow-receiver send timeout,
  max relays, kill switch, duplicate PC replacement, max PC sockets, byte
  rate, session byte cap, per-PC relay cap, register rate limit, and lock
  release while a slow close is pending.
- `server/tests/test_relay_security.py`: bad/stale/replayed registration
  proofs, token expiry/role/route/replay, unauthorized matching, query
  token rejection, TLS enforcement and proxy mode, Host-header safety,
  payload validation, binary-only tunnel, bounded cache/limiter state,
  cleanup of counters and routes (including active pairs).
- `server/tests/test_relay_client.py`: PC registration, LAN works with relay
  down.
- `server/tests/test_relay_e2e.py`: end-to-end v2 handshake through relay,
  v1/legacy rejection with LAN v1 intact, non-loopback outbound socket,
  no-plaintext-marker log/memory check, phone reconnect, relay restart
  recovery.
- `server/tests/test_relay_exit.py`: remote control, screen frame, file
  upload, early rejection over the relay upload cap.
- `mobile/test/relay_fallback_test.dart`, `relay_retry_test.dart`,
  `relay_swap_test.dart`: LAN fallback, retry, header auth, pin mismatch
  4426.
- Still open: hosted relay on two real networks with a physical phone; see
  `docs/TESTING.md`.

## 10. Hosting decisions still needed (none selected)

No provider, domain, owner or budget is selected in this document.

| Decision | Why it is needed | Status |
|---|---|---|
| Hosting provider and service type | Cost, control, IPv4/IPv6, TLS termination, logs, restarts. | Not selected |
| Domain name and DNS owner | Needed for `wss://` relay URL and app configuration. | Not selected |
| Outer TLS certificate and reverse-proxy mode | Set `public_url`, `require_tls`, and `trust_proxy_headers` only behind a trusted proxy. | Not selected |
| Operator/owner and on-call contact | Runs kill switch, deploys, rotates keys, handles abuse. | Not selected |
| Monthly bandwidth and cost budget | Relay carries screen/input/file bytes. | Not selected |
| Capacity target | Sizes `max_relays`, `max_session_bytes`, rates and host. | Not selected |
| Persistent rendezvous signing key and rotation | Default ephemeral key must be replaced for hosting; two-key rotation plan. | Not selected |
| Relay signing-key distribution/pinning for clients | PC has optional pin; Flutter has no pinned relay key yet. | Not selected |
| Kill-switch admin mechanism and authority | Core `kill()` exists; no protected remote admin endpoint yet. | Not selected |
| Log destination, access and retention | Metadata only; retention 0–7 days proposed. | Not selected |
| Privacy notice / terms text | What metadata users consent to. | Not selected |
| Hosted two-network release check | Requires hosted relay and physical phone on a second network. | Not selected |

## 11. Unresolved issues and prototype gaps

1. Hosted two-network check is not done: no real phone on cellular/other
   network against a hosted relay. R6 exit criteria stay open.
2. No persistent signing key file/rotation and no protected remote kill
   switch admin endpoint are implemented; both depend on hosting decisions.
3. Flutter does not verify token signatures itself (the relay does); a
   pinned relay signing key for the app needs a key distribution decision.
4. The PC relay client maintains one relay socket at a time. Concurrent
   relays per PC are enforced by the service but not opened by the current
   client.
5. Metadata logging and retention are not configured beyond server logging;
   no hosted log pipeline exists.
6. The default relay session cap is 600,000,000 bytes after R10. The required
   physical 500 MB relay acceptance and operator capacity decision remain
   open; screen and files share the configured session budget.
7. Windows CI relay checks were not run in this Linux workspace; run the
   Windows CI job before release.
8. Relay status is in memory only; a relay restart drops active sessions
   (PC clients reconnect, phone must re-match). Durable routes are not used
   because Option A derives them from the PC key.
