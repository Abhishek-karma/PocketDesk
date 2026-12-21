# ADR-0004 — Device identity keys and short-lived session grants

- Status: accepted
- Date: 2026-12-21
- Related: `docs/AUDIT.md` §3.1–3.2, `docs/PROTOCOL-V2.md` §3–4, `docs/THREAT-MODEL.md` T-01–T-07

## Context

The current identity is a 256-bit bearer token per device. It does not expire,
is the only proof of identity, gives all paired devices full control, and the
server has no session object. This is acceptable for attended LAN but weak for
internet and unusable for unattended policy.

## Decision

- Each phone generates a device key pair at pairing. The private key stays in
  Android Keystore/Flutter secure storage; the public key is bound to a
  server-issued device id.
- v2 authentication is a signed challenge over a single-use nonce with a
  pinned server identity. The TLS certificate can change without changing the
  server identity; server identity fingerprint is pinned independently of LAN
  IP and independent of the relay. The phone verifies the server identity key
  and signature from data it obtained out of band (pairing QR or manual
  fingerprint). A relay match or relay token never replaces this check.
- After authentication the server creates a session record with a permission
  set, controller role, trust mode and expiry. Session grants are not
  persisted; reconnect re-authenticates (short resume window for the same
  device).
- Legacy bearer tokens remain valid on LAN only during migration and map to a
  device record with trust state `trusted_attended` and a legacy-token auth
  marker. They cannot be used on internet profiles; the server rejects them
  there with `error: forbidden`, close **4403**. A legacy session is never
  unattended. A legacy token used through `hello_v2` (the `legacy_token`
  method) gets the least-privilege v2 permission set from ADR-0005, not the
  full v1 capabilities; the PC can grant more later per device. A legacy v1
  `hello` session keeps v1 behaviour unchanged.
- Downgrade prevention: the server fixes the transport profile and auth
  methods from where the connection arrives, not from a client claim. On
  internet profiles it accepts only v2 `hello_v2` with a device-key signature;
  v1 `hello` and legacy-token auth are rejected with **4403**. A v2 client that
  has a device key requires `v = 2` and `device_key` in the challenge and
  closes **4402** if they are missing; it never falls back to v1 or a token.
  LAN v1 fallback is only for legacy records with no device key, after warning
  the user. Version is fixed per connection; a second handshake is rejected.
- Pairing and approval codes: 6 digits, TTL default and maximum 120 s,
  single-use atomic consume, 5 wrong attempts burn the code, per-code
  attempt cap, per-source and global rate limits (20 requests/min default),
  and a 5-minute cooldown after 5 failures in 5 minutes. Each flow has its own
  code. On the relay path, per-source limits also key on the relay route id and
  device id because the phone's source IP is the relay egress address. Codes
  travel only inside the end-to-end TLS channel and are never logged.
- Revocation removes the public key and closes all live sessions for that
  device.

## Consequences

- Flutter needs key storage and signing code; pairing UX now includes key
  binding. No user account system is introduced: the PC remains the source of
  trust.
- If the phone is wiped, the key is lost and the user must re-pair (old record
  revoked on the PC).
- The exact signature encoding and key rotation need test vectors before
  implementation (`PROTOCOL-V2.md` §10).
- Use a vetted library for signatures and key handling, and the platform
  secure store for private keys. Do not write custom cryptography. Evaluate
  candidate crypto/key-storage dependencies (maintenance, licence, audit,
  native footprint, Android Keystore support) and record the choice before
  adding one.
- The pairing store must be per flow (not the current process-wide single
  code) and needs a route-aware key for relay rate limits. This depends on the
  rendezvous/relay route id and short-lived route token.
- Downgrade tests are mandatory: v1 `hello` on relay rejected, legacy token on
  relay rejected, v2 client refuses a challenge without `device_key`/v2, and
  a stored device key never takes the LAN legacy fallback.
- Key generation in hardware-backed storage is desirable but not required; do
  not add a heavy plugin without a measured need.
