# ADR-0004 — Device identity keys, sessions and permissions on LAN

- Status: accepted (amended 2026-12-25 — LAN-only v1 scope; the relay/internet,
  unattended and per-session-approval parts of the original decision were
  removed)
- Date: 2026-12-21
- Related: `docs/PROTOCOL-V2.md` §3–4, `docs/THREAT-MODEL.md` §4.1, `docs/REQUIREMENTS.md` R1

## Context

The v1 identity is a 256-bit bearer token per device. It does not expire, is
the only proof of identity, gives all paired devices full control, and the
server has no session object. That is acceptable for a LAN-only product but
leaves the phone holding a reusable secret and gives no per-device permission
or key-based host verification.

## Decision

- Each phone generates an Ed25519 device key pair at pairing. The private key
  stays in Android Keystore/Flutter secure storage; the public key is bound to
  a server-issued device id.
- The PC keeps a long-lived Ed25519 **server identity key** whose SHA-256
  fingerprint the app pins from the QR/manual pairing data; the TLS certificate
  stays for the TLS layer. The phone verifies the server identity key and
  signature itself (independent of any network path).
- v2 authentication is a signed challenge over a single-use nonce:
  `signature = Ed25519(device_key, "<device_id>:<nonce>:<server fingerprint>")`.
  Replayed nonces, bad signatures, revoked keys and wrong server identity fail
  with `auth_failed` (close 4401); a pin change closes **4426**.
- After authentication the server creates a session record with a permission
  set and controller role. Session grants are not persisted; reconnect
  re-authenticates with a fresh `hello_v2` (short 120 s resume window for the
  same device id). v2 sessions have a 900 s idle timeout.
- Legacy bearer tokens remain valid on LAN only for existing/legacy records
  and the `/pair` fallback. A legacy token for a record that has a device key
  is rejected with `forbidden` (4403); a legacy token used through `hello_v2`
  gets the least-privilege v2 permission set (`input.pointer`,
  `input.keyboard`, `input.media`, `screen.view`, `files.upload`); a legacy v1
  `hello` session keeps v1 behaviour.
- A v2 client that has a device key requires `v = 2` and `device_key` in the
  challenge and closes **4402** if they are missing; it never falls back to v1
  or a token. LAN v1 fallback is only for legacy records with no device key,
  after warning the user. Version is fixed per connection; a second handshake
  is rejected.
- Pairing codes: 6 digits, TTL default and maximum 120 s, single-use atomic
  consume, 5 wrong attempts burn the code, per-source lockout (5 failures in
  5 minutes → 5 minutes) and global limit (20 requests/minute per PC). Each
  tray pairing flow has its own code; the LAN QR code is accepted once by
  `pair_request` under the same rules. Codes travel only inside TLS and are
  never logged.
- Pairing always creates a `trusted_attended` device record; there is no
  unattended state and no per-session approval code. Revocation removes the
  public key and closes all live sessions for that device.
- Device permissions default to least privilege: `input.pointer`,
  `input.keyboard`, `input.media`, `screen.view`, `files.upload` on;
  `input.system` off unless granted and the server `system` cap is enabled.

## Consequences

- Flutter stores the device key and pins the server identity fingerprint; no
  reusable bearer token is stored for key-paired devices.
- If the phone is wiped, the key is lost and the user must re-pair (the old
  record is revoked on the PC).
- The device store (`devices.json`) replaces token-only storage; legacy
  `tokens.json` migrates idempotently.
- Use the vetted `cryptography` library for Ed25519; no custom cryptography.
- Tests must cover bad signatures, replayed nonces, revoked keys, legacy-token
  least privilege, downgrade refusal and resume/idle behaviour (see
  `server/tests/test_v2_handshake.py`).
