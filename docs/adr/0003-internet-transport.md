# ADR-0003 — Internet transport: rendezvous + opaque byte relay first; WebRTC later for screen

- Status: accepted
- Date: 2026-12-21
- Related: `docs/ARCHITECTURE-REMOTE.md` §4, `docs/PROTOCOL-V2.md` §2.1, `docs/AUDIT.md` §5

## Context

The current server refuses non-private source IPs and advertises only LAN
addresses. Certificates are tied to LAN IPs and regenerate on DHCP change.
There is no rendezvous, relay, STUN/TURN or WebRTC code.

Internet access needs: address discovery, NAT traversal, and efficient data
transport. Options evaluated:

1. Manual port forwarding / VPN — works for experts, not a consumer feature,
   and exposes the listener publicly.
2. Rendezvous + byte relay — both sides connect outbound; relay forwards
   opaque TLS bytes; reuses the existing protocol; works through restrictive
   NAT.
3. Direct connection after rendezvous — lower latency, no relay bandwidth,
   but needs traversal logic and fallback.
4. WebRTC (ICE + DTLS-SRTP + DataChannel) — best for lossy real-time video,
   but a heavy dependency on the Python PC side and Android side, plus TURN
   operations.

## Decision

- Ship **rendezvous + byte relay** as the first internet path for control,
  input, files and the existing JPEG screen stream. TLS stays end-to-end
  between phone and PC; the relay never terminates TLS and cannot read
  payload. On this path both PC and phone connect outbound; the PC has no
  public inbound listener or firewall rule.
- Relay cryptographic boundary (mandatory):
  - The TLS 1.2+ (prefer 1.3) session is established directly between phone
    and PC through the relay tunnel. Only the endpoints hold the TLS keys,
    the server identity key and device keys.
  - The relay holds no certificate private key, server identity key, device
    public/private key, pairing code or session key. It does not accept a TLS
    handshake for the session and does not parse application frames or
    protocol versions.
  - The relay copies the TLS byte stream unchanged. Modification or injection
    fails TLS integrity checks. The relay sees only routing ids, relay tokens,
    timing, byte counts and TLS record sizes.
  - Host identity verification is independent of the relay. The phone pins
    the server identity key (fingerprint delivered out of band, for example by
    the pairing QR or code screen) and checks a server signature in the v2
    handshake. A relay match, a relay token or a relay-supplied identity is
    never proof of the host identity. A changed or missing identity fails
    closed (close **4426** on a pin change).
  - The relay cannot change the protocol version or auth method because it
    cannot read or alter the encrypted stream. Internet profiles still require
    v2 device-key auth (`docs/adr/0004-device-identity-and-sessions.md`).
  - A mandatory test sends a known plaintext marker through a control, screen
    and file session and checks that relay logs, captured relay traffic and
    relay process memory do not contain it.
- Treat **direct connection** as an optional post-MVP upgrade (R8), not a
  requirement for the first internet release. Before coding it, a separate ADR
  must choose the NAT traversal method (for example TCP hole punching or a UDP
  transport). A direct path may create a temporary NAT mapping from outbound
  traffic, but it must not add a permanent public inbound listener or firewall
  rule. The session protocol, TLS authentication and server-side trust checks
  stay identical, and the relay remains the automatic fallback.
- Evaluate **WebRTC/H.264** for screen media only after measuring JPEG-over-TLS
  cost and loss behaviour on real networks. Adopt it only with an approval for
  new dependencies (`aiortc`, Flutter WebRTC plugin, TURN) and an ADR update.
- The relay is self-hostable and has a kill switch; it authenticates routing
  with signed short-lived tokens but never grants device trust.
- Cryptographic dependencies are evaluated before adoption: record the
  candidate library, maturity, maintenance, licence, audit status and native
  footprint in an ADR or the R5/R6 notes before adding it. Never implement
  custom cryptography (no custom cipher, signature scheme, key exchange or
  TLS). Reuse the platform TLS stack and vetted libraries only. This applies
  to device keys, server identity keys, key storage, relay tokens and any
  future WebRTC/TURN work.
- The relay host, domain, owner and bandwidth budget are not selected by this
  ADR. They need a human decision before R6; do not pick a provider or budget
  on the user's behalf.

## Consequences

- A new hosted/self-hosted component is required. Hosting provider, domain,
  ownership and bandwidth budget need a human decision before R6; none is
  chosen here.
- Relay adds latency and bandwidth cost when direct is unavailable. Metadata
  (timing, byte counts) is visible to the relay.
- Control and file features do not wait for video codecs. Screen quality over
  internet may stay limited until the WebRTC decision.
- Direct connection is gated by its own ADR; if it cannot work reliably and
  securely on common networks, the relay remains the only internet path.
- The relay must enforce the same frame/session limits to avoid abuse. It
  cannot be used to read payload, terminate TLS or downgrade the protocol.
- Rate limits for pairing and approval on the relay path cannot rely on the
  phone's source IP alone (it is the relay egress IP); they must key on the
  relay route id and device id as well (`docs/PROTOCOL-V2.md` §5.1).

## Amendment 2026-12-22 — R6 hardening decisions

- **Stable route id (Option A):** `route_id` is derived from the PC's
  persistent server identity public key: `r_` plus the first 128 bits of
  SHA-256("pocketdesk-route-v1" || public key). No relay route table is
  needed. Rotating the PC identity key changes the route and requires a
  re-pair (**4426**).
- **Registration proof:** PC registration signs
  `pocketdesk-register-v1\n<route_id>\n<nonce>\n<timestamp>` with the server
  identity key; the service checks timestamp (±300 s), single-use nonce and
  the derived route/fingerprint.
- **Signed tokens:** Ed25519 over `pd1.<base64url payload>.<base64url sig>`;
  claims bind role (`pc` or `relay`), route, `iat`, `exp` and single-use
  `jti`. Default TTLs are 300 s for PC tokens and 60 s for session tokens.
  Uses the existing vetted `cryptography` library; no new dependency.
- **Header auth and split paths:** tokens travel only in
  `Authorization: Bearer`, on `/relay/pc` and `/relay/phone`. Query-string
  tokens and the old `/relay` path are rejected. Response URLs are built from
  configured `public_url` or the local listening socket, never the `Host`
  header.
- **TLS required for public deployments:** `require_tls` defaults to on;
  HTTP gets `tls_required`, plain WebSocket upgrades close 4413. Plain HTTP
  is only for explicit tests/private development. Reverse-proxy header trust
  is off by default.
- **Pairing and approval codes:** remain exclusively inside end-to-end TLS;
  the relay API never accepts or forwards them to rendezvous.
- **Binary-only tunnel and bounded state:** the relay forwards only binary
  WebSocket frames (text closes 4409) and caps message size, byte rate,
  session bytes, idle time, relays, PC sockets and rate/replay/nonce cache
  entries. Replay caches prune expired entries but never evict live entries
  for capacity. A full cache rejects new registrations or attachments with a
  distinct `replay_cache_full` error, while actual reuse remains
  `replayed_nonce` or `token_reused`. Nonces are retained through the full
  signed timestamp validity window, including future timestamps. Match
  requires a live attached PC; no offline route lease queue.
  A new PC attachment replaces the idle PC socket for the same route (4413
  `replaced`).
- **R10 upload limits:** relay sessions and `Settings.relay_session_max_bytes`
  default to 600,000,000 bytes. Internet profiles reject `file_begin` above
  that limit early with `too_large`. Screen, control and file bytes share one
  session budget. Credit mode uses 256 KiB windows and chunks, with PC-wide
  concurrency and storage quotas.
- **Phone retry/fallback:** a failed relay match falls back to LAN for that
  attempt only; the next reconnect tries the relay again. PC relays retry
  registration/attach with backoff and re-attach after session end or relay
  restart.
- Hosting provider, domain, persistent signing key, remote kill-switch admin
  and budget remain unselected.
