# ADR-0006 — JPEG screen streaming with a shared capture pipeline; video codecs out of v1

- Status: accepted (amended 2026-12-25 — LAN-only v1 scope)
- Date: 2026-12-21
- Related: `docs/M8-PLAN.md`, `docs/PERF.md`

## Context

Screen streaming is JPEG (`0x01`) from `mss` + Pillow at up to 512 KiB per
frame, with cursor compositing, idle detection and ack-lag adaptation. Each
connection owns its own `ScreenStreamer` and capture thread. Video codecs
(H.264/VP8/WebRTC) add heavy dependencies and encoder work and are not part of
the v1 LAN product.

## Decision

1. Keep JPEG + `0x01` as the only v1 screen format, with the 512 KiB per-frame
   cap and the existing backpressure/idle/adaptive-quality rules.
2. Keep one capture pipeline per monitor in the server process; viewing
   sessions subscribe with their own fps/quality/scale budget and frame skip
   on a full send buffer.
3. Do not add a second encoder or codec negotiation in v1. A future codec
   would require its own ADR, dependency approval and benchmark.

## Consequences

- Multiple viewers on one monitor do not duplicate capture/encode.
- No new dependency; the v1 512 KiB frame cap stays.
- Static-desktop/idle targets are measured in `docs/PERF.md`; physical-phone
  streaming quality remains a manual check.
