# ADR-0005 — Attended and unattended access policy with least privilege

- Status: accepted
- Date: 2026-12-21
- Related: `docs/THREAT-MODEL.md` T-08–T-12, `docs/ARCHITECTURE-REMOTE.md` §6

## Context

Today any paired device can connect, stream, inject input, upload files, and
use system actions only when the PC enables that cap globally. There is no
per-session approval and no way to limit a device's features. Unattended access
is requested for the new phase but is the riskiest mode.

## Decision

- Trust states: `new`, `attended_only`, `trusted_attended`, `trusted_unattended`.
- A legacy token used through the v2 `legacy_token` method maps to
  `trusted_attended` with the least-privilege v2 permission set below (not
  full v1 capabilities). A legacy v1 `hello` session keeps v1 behaviour.
- Pairing creates at most `trusted_attended`. Unattended is off by default and
  can only be enabled by an explicit PC-side per-device action.
- Per-device permissions default to least privilege:
  `input.pointer`, `input.keyboard`, `input.media`, `screen.view`,
  `files.upload` on; `input.system`, `files.download`, `unattended` off.
- Internet sessions for devices without `unattended` require a fresh attended
  approval (one-time code on the PC, tray accept later). LAN v1 trusted
  devices keep the current reconnect behaviour. A LAN v2 `trusted_attended`
  device starts active without a new approval.
- Screen and input require an active Windows desktop. Lock screen, UAC secure
  desktop and sign-in support is implemented through the service/agent path:
  attended sessions may use those states only when the agent has
  secure-desktop access (LocalSystem in the active console session), and
  unattended sessions still require an unlocked desktop and get `not_available`
  on lock, secure and sign-in states. A lock/secure transition releases held
  input and keeps an authorized session connected; it never unlocks or
  bypasses Windows authentication. With no active (logged-in) desktop, the
  service advertises no desktop capability and rejects screen/input requests
  with `not_available`. The session may stay connected for status and other
  permitted features. Real Windows verification is still open.
- `trusted_unattended` sessions have both an absolute expiry (initial default
  7 days) and an inactivity timeout (initial default 900 s). Both are
  configurable on the PC and cannot be disabled for unattended sessions.
  Expiry closes the session and releases held input. Reconnect requires a
  fresh device-key handshake; while the device stays `trusted_unattended`, no
  person at the PC is needed. Attended LAN v2 sessions may use no absolute
  limit, and v1 LAN keeps its current behaviour.
- Idle activity (approved; canonical list in `docs/PROTOCOL-V2.md` §4.1.1):
  only an accepted client feature or control message resets idle. Input
  (`move`, `click`, `down`, `up`, `scroll`, `zoom`, `tap_abs`, `pointer_abs`,
  `text`, `key`, `hotkey`, `media`, `present`, `system`), screen control
  (`screen_start`, `screen_update`, `screen_stop`), file transfer
  (`file_begin`, each accepted `0x02` chunk, `file_end`, `file_cancel`) and
  `control_request` count. `ping`/`pong`, `screen_ack`,
  server pushes (`screen_info`, screen frames, `file_progress`, `caps`,
  `permissions`, etc.), errors, rate-limited or forbidden messages, and
  unknown types do not count. An approved 900 s passive-viewer timeout
  applies in v2.0: a viewer that only receives screen frames and sends
  `screen_ack` closes after `idle_timeout_s`. A pending session closes with
  **4401** if not approved within the ≤ 120 s approval-code TTL.
- Pairing and approval codes follow the approved rules in ADR-0004: 6
  digits, 120 s TTL (default and maximum), single use, 5 wrong attempts burn
  the code, layered rate limits (per PC global 20 requests/min plus
  per-source/route-id/device-id limits so one attacker cannot exhaust the
  global limit), and a 5-minute lockout after 5 failures in 5 minutes. The PC
  shows the code first; tray Accept/Reject is later.
- Downgrade prevention: internet sessions always use v2 device-key auth. v1
  handshakes, legacy tokens and v2 clients without a v2/device-key challenge
  do not proceed. Legacy-token sessions are LAN-only and attended.
- v2 sessions use one input controller at a time; other sessions may view if
  allowed. Permission changes and revocation apply to live sessions
  immediately. Turning `unattended` off closes pending and live unattended
  sessions.
- The PC indicator is always visible while any session is active. No hidden
  session mode.

## Consequences

- Tray needs a real Devices view with trust state, permissions and toggles.
- Attended internet flow adds one user step (code or approval).
- Users may need to enable unattended per device before it works; that is
  intentional.
- Tests must cover every permission denial, live permission change, live
  revoke, active-desktop refusal, idle/absolute expiry (not extended by
  heartbeats or `screen_ack`), pending approval timeout, and reconnect
  re-authentication, including through the relay.
