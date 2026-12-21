# ADR-0006 — Shared capture pipeline now, video codec only after measurement

- Status: accepted
- Date: 2026-12-21
- Related: `docs/AUDIT.md` §3.5, `docs/ARCHITECTURE-REMOTE.md` §5.2, `docs/M8-PLAN.md`

## Context

Screen streaming is JPEG (`0x01`) from `mss` + Pillow at up to 512 KiB per
frame, with cursor compositing, idle detection and ack-lag adaptation. Each
connection owns its own `ScreenStreamer` and capture thread. The M7
measurement showed ~49% of one core at 15 fps, quality 60, scale 0.5
(`PERF.md`); M8 idle/cursor changes are implemented but their CPU targets are
not yet verified.

Over the internet, JPEG at that size is costly in bandwidth and suffers on
packet loss. H.264/VP8 with a real-time transport is the usual answer, but it
adds heavy dependencies and encoder work.

## Decision

1. Keep JPEG + `0x01` for LAN, for the v2.0 internet release (JPEG over
   end-to-end TLS through the relay), and as the fallback.
2. Extract one shared capture pipeline per monitor in the interactive agent;
   sessions subscribe with their own fps/quality/scale budget. Keep frame skip
   on a full send buffer.
3. Add an `VideoEncoder` seam and codec negotiation (`screen_start.codec`) in
   v2, but do not add a second encoder until the M8 performance targets are
   verified and the WebRTC decision in ADR-0003 has data.
4. Prefer hardware H.264 (Media Foundation) with software fallback if video is
   adopted; keyframe on join/loss and every ≤ 2 s; adapt bitrate from
   ack/RTT/loss, not only ack lag.

## Consequences

- Multiple viewers on one monitor stop duplicating capture/encode.
- Moving capture into the agent process (ADR-0002) is a prerequisite for the
  shared pipeline.
- No new dependency now; WebRTC/H.264 work is gated by a benchmark and human
  approval. No H.264 work is required for the first internet release.
- The v1 512 KiB frame cap stays until a new codec/frame type defines its own
  bound.
- Direct connection is deferred to R8 and WebRTC/H.264 to R9; v2.0 internet
  ships JPEG over end-to-end TLS through the relay.
