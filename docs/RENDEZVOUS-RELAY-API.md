# Rendezvous + byte relay API spec (R6)

Status: **draft, awaiting human approval on hosting, domain and budget.**

This spec defines the only internet path for v2.0. The relay forwards
opaque bytes. It never terminates TLS and never holds device, server or
session private keys.

## 1. Components
- **Rendezvous service**: matches a PC and a phone using a short pairing
  code. Issues signed, short-lived session tokens.
- **Relay service**: forwards opaque TLS bytes between PC and phone. It
  does not parse frames or protocol versions.

## 2. PC registration
- `POST /register` with `{device_id, server_identity_fingerprint, caps}`.
- PC holds an outbound TLS connection to the relay. No inbound port.
- Relay returns `{route_id, registration_token}`. Registration token is
  signed by the rendezvous key.

## 3. Phone connect
- Phone scans QR or enters a code. QR carries `route_id` and the pinned
  server identity fingerprint.
- `POST /match` with `{route_id, code}`. Rate limited per route, device
  and global.
- On success, rendezvous returns `{session_token, relay_url}`.

## 4. Relay session
- Phone and PC open outbound TLS to `relay_url` with `session_token`.
- Relay pairs the two sockets by `session_token` and forwards bytes.
- End-to-end TLS is kept between phone and PC. Relay sees only bytes.

## 5. Limits
- Per-session byte rate and idle timeout.
- Max relays per PC and global.
- Frame size limits enforced by endpoints, not relay.
- Kill switch: relay can drop a session on abuse.

## 6. Security
- Host identity verified by phone using pinned PC key, independent of
  relay.
- v1/legacy auth rejected on internet profiles.
- Relay logs no payload and no protocol data.

## 7. Open decisions (human approval required)
- Hosting provider, domain, owner and budget.
- Rate limit values and max relay counts.
No deployment should happen until these are approved.
