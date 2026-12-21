# ADR-0008 — Central input arbitration and guaranteed release

- Status: accepted
- Date: 2026-12-21
- Related: `docs/AUDIT.md` §3.2/§3.4, `docs/ARCHITECTURE-REMOTE.md` §5.1, `docs/THREAT-MODEL.md` T-11/T-27

## Context

Input injectors are shared process-wide. Each WebSocket handler tracks its own
held buttons and keys and releases them on close, but the OS state is shared:
two connections can press/release the same button, and a client-side touchpad
can keep `_down = true` after a socket drop until the next gesture or dispose.
A v2 session model with a controller role needs a single place that knows who
owns input and what is pressed.

## Decision

- Add an `InputArbiter` in the interactive agent (or in-process for portable
  mode) behind the existing injector interfaces.
- It maps each session to its held buttons/keys and a controller role; only
  the controller's input messages are dispatched.
- It releases all held input for a session on: session close, revoke,
  permission removal, pause/panic, agent shutdown, and loss of the client
  socket. Keys pressed through `type_text`/`hotkey` are already self-releasing,
  but modifier state must still be tracked.
- Keep per-connection rate limits and `MoveAccumulator`; add a global cap.
- v1 LAN sessions keep the current multi-client behaviour behind a flag until
  v2 is the default; v2 sessions use single-controller.

## Consequences

- Stuck-button/stuck-modifier bugs become testable in one place.
- Multi-client LAN compatibility is preserved but isolated.
- The service/agent pipe must carry session-scoped input requests with the
  controller check done in the service/policy layer, not trusted from the
  agent.
