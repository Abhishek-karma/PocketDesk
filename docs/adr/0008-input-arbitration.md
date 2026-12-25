# ADR-0008 — Central input arbitration and guaranteed release

- Status: accepted (amended 2026-12-25 — LAN-only v1 scope)
- Date: 2026-12-21
- Related: `docs/THREAT-MODEL.md` §4.2, `docs/REQUIREMENTS.md` R2

## Context

Input injectors are shared process-wide. Each WebSocket handler tracks its own
held buttons and keys and releases them on close, but the OS state is shared:
two connections can press/release the same button, and a client-side touchpad
can keep `_down = true` after a socket drop until the next gesture or dispose.
A v2 session model with a controller role needs a single place that knows who
owns input and what is pressed.

## Decision

- Add an `InputArbiter` in-process behind the existing injector interfaces.
- It maps each session to its held buttons/keys and a controller role; only
  the controller's input messages are dispatched when single-controller mode
  is enabled.
- It releases all held input for a session on: session close, revoke,
  permission removal, pause/panic and loss of the client socket. Keys pressed
  through `type_text`/`hotkey` are already self-releasing, but modifier state
  must still be tracked.
- Keep per-connection rate limits and `MoveAccumulator`; add a global cap.
- v1 LAN sessions keep the current multi-client behaviour behind the
  `single_controller` flag (default off); v2 sessions can use the
  single-controller rule when the flag is enabled.

## Consequences

- Stuck-button/stuck-modifier bugs become testable in one place.
- Multi-client LAN compatibility is preserved but isolated.
