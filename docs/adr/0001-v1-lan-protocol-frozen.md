# ADR-0001 — Keep v1 LAN protocol frozen and additive

- Status: accepted
- Date: 2026-12-21
- Related: `docs/PROTOCOL.md`, `docs/PROTOCOL-V2.md`, `docs/AUDIT.md`

## Context

The repository ships a working LAN product: aiohttp TLS on port 8765, one-time
QR pairing, hashed bearer tokens, strict pydantic message validation and the
`0x01`/`0x02` binary frames. Existing Flutter, browser and packaged server
versions exchange these messages. The next phase adds internet access,
sessions and device keys. A clean rewrite would break installed phones and
lose tested security logic.

## Decision

- v1 messages, binary frames, close codes and limits stay unchanged for LAN
  clients. Any change to v1 is additive only (optional fields, new message
  types handled with `unknown_type` degradation).
- New handshake, session, permission and pairing flows use a v2 handshake in
  `docs/PROTOCOL-V2.md`. The server accepts both v1 and v2.
- New transports carry the same session protocol inside end-to-end TLS; they
  do not change LAN behaviour.

## Consequences

- Both versions must be tested until v1 clients are retired.
- Feature flags are needed for v1-compatible behaviour (for example
  multi-client input vs single controller).
- No silent re-pairing of existing phones; legacy tokens migrate to device
  records.
- Cost: extra compatibility code and tests in the server. Benefit: no
  downtime, rollback stays simple.
