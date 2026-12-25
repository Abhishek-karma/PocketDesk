# ADR-0007 — Keep file safety rules; add flow control and PC-wide quotas

- Status: accepted (amended 2026-12-25 — LAN-only v1 scope)
- Date: 2026-12-21
- Related: `docs/SECURITY.md` §8, `docs/PROTOCOL-V2.md` §4.2.1, `docs/THREAT-MODEL.md` §4.4

## Context

File upload works: sanitizer, temporary `.part` file, SHA-256 check, hard-link
collision-safe finalize, executable blocklist and 2 GiB/2-concurrent limits.
Weak points for larger transfers: 32 KiB chunks each scheduled with
`asyncio.to_thread`, no client backpressure in Flutter, limits counted per
connection (not per PC), no free-disk or total quota, and no resume.

## Decision

- Do not change the sanitizer, hash verification or final path rules in
  `SECURITY.md` §8.
- Add credit-based flow control (`file_credit_request`/`file_credit` in
  `PROTOCOL-V2.md`) and batch writes off the event loop; Flutter must respect
  the credit window. Use 256 KiB windows and chunks, with the next window
  granted only after a client credit request.
- Enforce limits per PC, not per connection: max active uploads, per-device and
  total quota, minimum free disk space. Reject early at `file_begin`.
- Keep the blocked executable extension list current (`.exe .bat .cmd .ps1
  .msi .scr .vbs .js .hta .lnk .jar .reg .com`) unless `allow_executables` is
  enabled.
- Keep PC → phone and resume out of v1; design `direction`/offset fields
  additively when needed.
- Extension blocking remains a speed bump; never auto-open received files and
  do not claim antivirus protection.

## Consequences

- Old v1 clients stay accepted with the per-frame limit. The server does not
  require flow control for large files.
- New config keys and tests are required; quota errors reuse `too_large` and
  `forbidden` codes.
- Resumable uploads need a persisted partial-file policy and cleanup on crash;
  that is later work.
