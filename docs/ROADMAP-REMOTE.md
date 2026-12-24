# Next-phase roadmap — LAN + internet remote access

Work in this order: finish R6, validate R6 on two physical networks, then
complete R10, then R11, and only then evaluate R8 and R9. Do not start a
milestone until the previous milestone's exit criteria pass. Tick a box in
the same commit as the work. Update
`docs/PROTOCOL-V2.md` or `docs/PROTOCOL.md` before code when a wire message
changes. Every milestone must keep the current LAN v1 path working.

Design inputs: `docs/AUDIT.md`, `docs/ARCHITECTURE-REMOTE.md`,
`docs/PROTOCOL-V2.md`, `docs/THREAT-MODEL.md`, `docs/adr/`.

## Milestone R0 — Baseline guards (no behaviour change)
- [x] Add a Flutter CI job (`flutter analyze`, `flutter test`) and a Windows job (`pytest` on Windows, at least protocol/auth/WS/files).
- [x] Add `node --check` already present; keep web asset whitelist in sync. (All 7 web JS files are checked and match the `http_server.py` whitelist plus `style.css`.)
- [x] Tag a v1 regression checklist/run: pair (QR + manual), hello/caps, ping, touchpad/keyboard, screen start/frame/ack/stop, file upload + checksum, revoke, panic, close codes. (`docs/V1-REGRESSION.md`; the manual Windows/Android run is waived by the user on 2026-12-21 for now and stays required before release.)
- [x] Remove unused `pyautogui` dependency only after confirming nothing imports it; record the result. (Confirmed no source or test imports it; removed from `server/pyproject.toml` and the `docs/ARCHITECTURE.md` fallback note.)
**Exit:** CI runs both clients; v1 regression suite is green and documented.

## Milestone R1 — Behaviour-neutral server split
- [x] Split `transport/ws_server.py` into transport, session, input, screen and file handlers with no wire/logic change.
- [x] Introduce a `Session` object holding per-connection auth, permissions placeholder, screen state, file state and held input.
- [x] Split `protocol/messages.py` only if needed to stay under the 400-line rule; add golden tests first.
**Exit:** all existing server tests pass unchanged; no protocol diff; file sizes under limit.

## Milestone R2 — Device records and migration
- [x] Replace the token-only store with a device record: `device_id`, name, token hash (legacy marker), public key (nullable), permissions, trust state (`trusted_attended` for migrated LAN devices), created/last-seen.
- [x] Read existing `tokens.json` and migrate atomically and idempotently; keep v1 token auth working.
- [x] Add tests for migration, rollback (old file still readable), revoke and throttled last-seen writes.
**Exit:** existing paired phones still connect with v1; store migration is tested; no secrets in logs.

## Milestone R3 — Permissions, controller role, input arbiter
- [x] Enforce per-device permissions in dispatch; default least privilege (`system` off, `unattended` off).
- [x] Add single-controller rule behind a flag (default off for LAN v1), `control_request`/`control_granted`/`control_denied`.
- [x] Add `InputArbiter`: session ownership, global held-state, release-all on session close/revoke/pause/agent error; flush release on client disconnect.
- [x] Fix Flutter touchpad stale `_down` on connection loss; test it.
**Exit:** permission denial tests, controller conflict test, release-on-drop test pass; v1 LAN behaviour unchanged with flag off.

## Milestone R4 — Windows service + interactive agent
- [x] Service owns settings, device records, policy, LAN listener and (later) relay links; runs in background session.
- [x] Interactive agent owns screen capture, encoding, injectors, tray and panic hotkey; connects to service over ACL-restricted named pipe with session handles.
- [x] Agent reports "no active desktop" when no user is logged in or the desktop is locked/secure; service omits screen/mouse/keyboard/media/system caps and rejects those requests with `not_available`. Other permitted features remain subject to policy.
- [x] Installer: optional service install/uninstall with admin; portable single-process mode remains.
- [x] Kill-agent test: service closes sessions and releases remote grants; held input released.
**Exit:** unattended PC starts service before login; agent works after login; current LAN flow passes with portable mode and service mode.
**Secure-desktop note (2026-12-24):** desktop state detection (`active`, `locked`, `sign_in`, `secure`, `none`), LocalSystem secure-desktop access check, input-desktop attach for capture/input, authenticated agent state reporting (token plus session handle), service policy/cap updates with held-input release and live session retention, and screen-info re-emission on geometry change are implemented and covered by `server/tests/test_secure_desktop.py` (Linux, fakes). The Windows service wrapper launches and supervises the LocalSystem agent in the active console session, the installer configures the LocalSystem service and ProgramData ACL, and agent IPC uses an ACL-restricted named pipe with token-protected loopback TCP as the fallback; these are covered by `server/tests/test_agent_lifecycle.py` with fakes. Still open: real Windows 10/11 verification of the service install, automatic launch, pipe ACL and lock/sign-in/UAC capture and input.

## Milestone R5 — Device keys and v2 handshake
- [x] Phone generates device key pair at pairing; private key in secure storage/Keystore; public key sent in `pair_request`.
- [x] Evaluate crypto/key-storage dependencies before adoption (vetted library, no custom cryptography); record the choice.
- [x] Server identity key with stable fingerprint; QR includes it; Flutter pins it. Host identity verification is independent of the relay: the phone verifies the pinned key and server signature itself (relay match/token never counts); a pin change closes **4426**.
- [x] Implement `challenge` / `hello_v2` with nonce, signature check, expiry, replay rejection, `v = 2`, and the legacy token path on LAN only. Derive the transport profile from the server listener/relay tunnel; reject v1 `hello` and legacy tokens on internet profiles with **4403**; make v2 clients require `v = 2`/`device_key` and never fall back. A legacy token used through `hello_v2` gets the approved least-privilege v2 permission set (ADR-0005), not full v1 capabilities; v1 `hello` keeps v1 behaviour.
- [x] Session grants (`pending`/`active`, `expires_at`, `idle_timeout_s`, reconnect/resume grace window); unattended sessions enforce absolute expiry (default 7 days) and idle timeout (default 900 s, limits cannot be disabled) and require fresh auth on reconnect. Implement the exact activity list in `PROTOCOL-V2.md` §4.1.1: only accepted input, screen-control, file-transfer chunks and control requests reset idle; `ping`/`pong`, `screen_ack`, server pushes and rejected messages do not.
- [x] Update `PROTOCOL-V2.md` with signature test vectors; add tests for bad signature, replayed nonce, revoked key, version mismatch, legacy token, legacy-token v2 least privilege, legacy/v1 rejected on relay, relay swap/wrong host key rejected independent of relay, and no silent client downgrade.
**Exit:** security tests in `THREAT-MODEL.md` §6 items 1 and 2 pass; v1 clients still connect on LAN.
## Milestone R6 — Rendezvous + byte relay
Relay/TLS is the only internet path for v2.0. Direct connection is optional and gated by R8.
- [x] Write a short rendezvous/relay API spec (registration, signed tokens, matching, limits) before code. (`docs/RENDEZVOUS-RELAY-API.md` updated for R6 hardening: identity-derived route ids, signed registration proof and tokens, header auth, split relay paths, TLS requirement, limits and bounded state. Hosting decisions and open issues are listed in spec §10–§11.)
- [x] Build a self-hostable rendezvous + relay service in Python/aiohttp (or approved equivalent): PC registers outbound, phone connects outbound, opaque byte forwarding only, kill switch. (Hardened: signed registration proof, signed single-use role/route-bound tokens, stable identity-derived `route_id`, stale-socket replacement, cleanup, binary-only tunnel, bounded state and payload validation; `relay/` modules: service, client, tokens, validation, limits, pump, maintenance.)
- [x] PC and phone connect to the relay with TLS kept end-to-end; the relay never terminates TLS, holds no endpoint private key or identity key, and does not parse frames or versions; no public inbound port on the PC. Internet profiles accept v2 device-key auth only.
- [x] Enforce protocol frame limits, per-session byte rate, idle timeouts, max relays, no payload logs; layered pairing/approval rate limits key on route id/device id and per PC globally; host identity verification uses the pinned PC key independent of the relay. (Layer limits in `auth/pairing.py`: per-source request bucket, per-source lockout, then per-PC global bucket that counts only requests passing the source layer; relay paths key on `route_id` before device binding and on the authenticated `device_id` after handshake, never the shared relay IP; third request while locked out sends `rate_limited` and closes **4413**. Tests in `test_pairing_rate_limits.py`; 30 tests passed in `test_pairing_rate_limits.py`, `test_auth.py` and `test_v2_handshake.py` on 2026-12-22.)
- [ ] Tests: relay session works from a second network; relay logs, bytes and memory show no plaintext marker; relay swap/fake identity rejected by host pin; v1/legacy rejected over relay; oversize/abuse rejected; relay down leaves LAN working. (Done: relay logs/state show no plaintext marker for a TLS session through the relay; oversize, byte rate, session byte cap, per-PC relay cap, idle, duplicate PC and register rate limit; relay down leaves LAN v1 pairing and `/ws` working. v1/legacy rejected through the relay tunnel while LAN v1 still works; relay swap to a fake server identity key rejected with 4426 by the Flutter host pin (`mobile/test/relay_swap_test.dart`); relay session over the primary non-loopback interface with a real outbound socket (`test_relay_session_over_non_loopback_interface`; passes on 2026-12-22, see `docs/TESTING.md`; skips if no non-loopback IPv4). Limit: both ends share one host, so NAT and two physical networks remain a manual release check. Functional exit checks added in `test_relay_exit.py`: remote control (mouse/keyboard/text), screen JPEG frame, and multi-chunk file upload through the relay with a v2 device-key session; the early over-limit upload check also passes; 4 passed on 2026-12-22, see `docs/TESTING.md`. Layered pairing/approval rate limits are covered by `test_pairing_rate_limits.py`. Still open for R6: hosted two-network check on real networks with a physical phone. R6 hardening tests added in `test_relay_security.py`, `test_relay_hardening.py`, `test_relay_e2e.py`, `test_relay_exit.py`, `test_relay_client.py`, `test_relay.py` and `mobile/test/relay_fallback_test.dart`, `relay_retry_test.dart`, `relay_swap_test.dart`; see `docs/TESTING.md`. R10 raised the relay session cap to 600,000,000 bytes and added credit flow control and storage quotas.)
**Exit:** attended internet control, screen (JPEG) and file upload work through the relay; threat-model items 13–17 pass. **Open:** hosted two-network release check with a physical phone, Windows CI run, and hosting decisions (provider, domain, budget, persistent signing key, remote kill-switch admin); R6 is not complete until those pass.

## Milestone R7 — Attended and unattended access UX
- [x] Internet pairing code (approved rules: 6 digits, 120 s TTL default/max, single use, 5-attempt burn, one code per flow, layered per-flow/per-route-device/global rate limits, 5-minute lockout) over the end-to-end channel; multi-pairing store with existing lockout counters. (Server `pair_request`/`pair_ok`, key-only device records, per-flow codes, layered limits, multi-flow wrong-attempt burn; tray `Show pairing code` creates and shows the code in the menu; Flutter `PairingService.pairV2` sends `pair_request` over the pinned v2 WebSocket with the device key and stores no bearer token; old LAN servers may use the v1 `/pair` fallback. Tests in `test_r7_pairing.py`, `test_r7_devices_ui.py`, `mobile/test/pairing_approval_flow_test.dart`. Manual LAN phone pair with the tray code is still a release check.)
- [x] Session approval (`approve_request`/`session_approved` with the same code rules and pending-session timeout; tray prompt is a later enhancement) for attended-only/internet attended devices. (One approval flow per pending session; `hello_ok` carries `pending: true`; tray shows the device and code in the menu and sends a notification; notifier callback; `not_approved` gate; TTL close **4401**, burn after 5 wrong, lockout **4413**, idle timer starts on approval. Flutter `DeskClient.approve` sends `approve_request`; `ApprovalScreen` accepts the 6-digit code; a wrong code shows an error and keeps the pairing; `session_approved` clears pending. Tests in `test_r7_pairing.py`, `test_r7_devices_ui.py`, `mobile/test/pairing_approval_flow_test.dart`, `mobile/test/approval_screen_test.dart`.)
- [x] Unattended session policy: active-desktop refusal, no lock-screen control, idle/absolute limits not extended by heartbeats, approved 900 s passive-viewer timeout, exact idle activity list, and live close when unattended is turned off. (Server: `Settings.unattended_idle_timeout_s` = 900 and `Settings.unattended_session_max_s` = 7 days, both validated above zero; `trusted_unattended` sessions get idle and absolute timers, `trusted_attended`/`attended_only` are off by default; exact §4.1.1 idle list used; absolute expiry closes **4401**, idle closes **4000**; turning unattended off via `DeviceStore.set_trust` closes live sessions **4401** within 2 s; active-desktop refusal unchanged; tests in `test_r7_unattended.py`.)
- [x] PC **Devices** UI: trust state, per-device permissions, unattended toggle (confirmed), last seen, revoke. (Tray **Devices** submenu lists each device with trust label, last-seen UTC time, checkable permission items, an **Unattended access** toggle behind a Yes/No confirmation dialog, Disconnect and Revoke; key-only v2 devices use their device id as the live/revoke digest. Live v2 sessions get `permissions` and `trust_changed` pushes; removing a permission stops the affected stream/upload or releases held input. UI tests cover menu data, confirmation gating and actions; visual check on a Windows tray is still manual.)
- [x] Audit log (local, no secrets) for pairing, approval, permission changes, revoke, session start/end, file saved. (`auth/audit.py` writes JSON lines to `audit.log` in the config dir; secret keys such as code/token/text are dropped; wired for v1/v2 pairing, approval request/grant, permission/unattended changes, revoke/revoke-all, session start/end and file saved; tests in `test_r7_devices_ui.py` check events and that codes, tokens and file content are absent.)
- [x] Revoke live device within 2 s; "Revoke all" works; lost-phone flow verified. (Key-only devices revoke by device id; live v2 sessions close **4401** in under 2 s; revoked id fails `hello_v2` with `auth_failed`; `Revoke all` closes live sessions and clears the store; tests in `test_r7_devices_ui.py`.)
- [x] Flutter UI for trust, approval code, and permission-denied states. (Settings shows the saved trust state; `ApprovalScreen` asks for the 6-digit approval code while `hello_ok` is pending; `permission denied` errors show a readable banner even while connected; wrong approval codes do not un-pair. Tests in `mobile/test/pairing_approval_flow_test.dart` and `mobile/test/approval_screen_test.dart`; real-device check is still manual.)
**Exit:** attended and unattended flows pass threat-model items 3–12; unattended is off by default.

## Milestone R10 — File transfer hardening
- [x] Credit-based flow control (`file_credit_request`/`file_credit`), larger off-loop writes, client backpressure in Flutter. Implemented on server and Flutter with 256 KiB credit windows and chunks; 300 KiB loopback upload and over-credit tests pass.
- [x] Per-PC concurrency, per-device/total quota, free-disk floor; early rejection at `file_begin`. Implemented with full declared-size reservations, persistent per-file device totals, current-file reconciliation, total quota and destination free-space checks; focused tests pass.
- [ ] Resume design (v2.1 candidate) only after MVP works.
- [ ] PC → phone remains out of scope until storage UX is designed.
**Exit:** 500 MB upload over relay is hash-verified with bounded memory and CPU target; quota tests pass. **Status:** R10 is marked complete on 2026-12-22. The local 500 MB relay upload passed SHA-256 verification on 2026-12-22 with stable process memory (about 106 MiB RSS). The hosted physical-device check and the local 500 MB/CPU rerun were skipped by owner decision on 2026-12-22 and are recorded as waived for R10 completion. Resume design and PC -> phone remain out of scope for the MVP.

## Milestone R11 — Performance, soak and release gates
- [x] Update `docs/PERF.md` with LAN and internet relay measurements (and direct only if R8 is adopted) for the target table in `ARCHITECTURE-REMOTE.md` §8. Done on 2026-12-22 with available local measurements; physical and hosted items remain open.
- [ ] 30-minute stream soak and 8-hour unattended soak with idle expiry/reconnect cycles; record memory/CPU and failures.
- [ ] Android release signing, physical-device QA (camera QR, background, orientation, wake lock) and Windows 10/11 clean-machine install/uninstall.
- [ ] Threat-model review sign-off; residual risks documented in `THREAT-MODEL.md`.
**Exit:** measurable acceptance criteria are met or explicitly waived with recorded reasons.
**Progress (2026-12-23):** Android release signing config and release workflow are implemented (no owner keystore used yet); Windows CI now runs a broader test set and builds EXE + installer; parser mutation fuzz test added; M8 features and physical-device acceptance procedures added. R11 boxes stay open until CI evidence, signing verification, hardware tests or written waivers exist.

**R11 status:** started 2026-12-22 after R10 completion. The local 30-minute stream soak passed on 2026-12-23 (`test_soak.py`, 14.7 fps, RSS +2.2%, 6.0% of one core, 0 errors; see `docs/PERF.md`). Still open: 8-hour unattended soak, physical-device QA, Windows clean-machine install/uninstall, hosted relay checks and threat-model review sign-off. A review checklist, residual-risk notes and sign-off record for a human reviewer are drafted in `docs/THREAT-MODEL.md` §8–§9; the sign-off is not done. Release-work started on branch `release/0.1.0-beta` on 2026-12-23: Android release signing configuration, CI expansion (format/Windows tests/packaging/release-signing verification), tag-triggered release workflow, relay retry fix, M8 web/Flutter features and physical-device test procedures. These still need CI runs, real signing secrets and hardware QA before any gate can be ticked.

## Milestone R8 — Direct connection evaluation (optional; requires ADR)
- [ ] Write an ADR that chooses the traversal method (for example TCP hole punching or a UDP transport) and security gate before code. Use no permanent public listener or firewall rule; relay stays the fallback.
- [ ] Prototype candidate exchange through the rendezvous; allow only a temporary NAT mapping from outbound traffic; fall back to relay on timeout.
- [ ] Keep the same TLS/session protocol on all paths with v2 device-key auth only (no v1/legacy fallback); classify transport in the session record; measure direct vs relay latency and reliability in `docs/PERF.md`.
**Exit:** ADR approved; direct path works on common home NATs if adopted, with automatic fallback and no security regression. If not reliable, keep relay as the only internet path.

## Milestone R9 — Screen media evaluation (WebRTC/H.264)
- [ ] Prototype H.264/VP8 encode in the agent (hardware first, software fallback) and WebRTC transport (if approved dependencies are acceptable).
- [ ] Benchmark against JPEG-over-TLS on CPU, bandwidth, latency, recovery on loss, and relay cost.
- [ ] Adopt only if it meets the internet targets in `ARCHITECTURE-REMOTE.md` §8 and an ADR records the decision and dependencies.
- [ ] Keep JPEG stream as fallback and for LAN.
**Exit:** decision recorded with data; no LAN regression; human approval for any new dependency.

## Later / backlog
Clipboard sync (security review first, M9) · PC → phone transfer (M10) · audio
streaming · cloud account sync (only if the PC-local trust store is not
enough) · WebP frame type (only if measured useful) · password/PIN protected
unattended override · better metadata protection for relay. macOS/Linux agent,
multi-user PC accounts, localization, automatic connection-quality presets,
remote printing, session recording/replay, multi-PC management in Flutter and
biometric app lock are frozen out of the active roadmap; existing working code
is preserved.

## Decisions

See `docs/AUDIT.md` §5. The human approved these design decisions (recorded in
ADRs 0001–0008, all accepted):

- End-to-end encrypted relay architecture (relay cannot decrypt; ACK 0003).
- Exact idle-activity rules (ACK 0005, `PROTOCOL-V2.md` §4.1.1).
- 120 s single-use pairing codes, 5 attempts, 5-minute lockout; layered rate
  limits so one source cannot exhaust the global limit (ACK 0004).
- Least-privilege v2 permissions for legacy v2 tokens; v1 `hello` unchanged.
- 900 s passive-viewer timeout for v2.0 (ACK 0005).
- Host identity verification independent of the relay (ACK 0003/0004).
- Evaluate crypto dependencies before adoption; never implement custom
  cryptography.
- Direct connectivity deferred to R8; WebRTC/H.264 deferred to R9.
- Device-only trust, unattended policy (7-day absolute/900 s idle limits),
  6-digit code first, JPEG over TLS for v2.0, optional service install, v1/v2
  coexistence.

- `route_id` persistence decision (2026-12-22, implemented): Option A is
  approved and implemented. `route_id` is derived from the PC's persistent
  server identity public key (`r_` + first 128 bits of SHA-256 over a
  domain-separated public key), so it survives PC and relay restarts. PC
  registration signs the route/nonce/timestamp with the server identity key;
  tokens use `Authorization: Bearer` on `/relay/pc` and `/relay/phone`;
  public deployments require HTTPS/WSS; pairing/approval codes stay inside
  end-to-end TLS. `DeskClient` still falls back to LAN for a failed relay
  attempt, and retries the relay on the next reconnect.

Still needing explicit approval (no decision is made here):

- Relay/rendezvous hosting provider, domain, owner, bandwidth budget,
  persistent rendezvous signing key/storage, relay key pinning in Flutter,
  protected remote kill-switch admin and log retention before hosting. No
  provider, domain or spending budget is selected in these docs.
- The chosen crypto/key-storage dependency for device keys, after evaluation
  (and later WebRTC/TURN dependencies in R9).
- R8 direct-connection ADR and R9 WebRTC/H.264 + TURN decision and costs.
- Hosted two-network relay release check with a physical phone (R6 exit
  criterion). The relay wire API spec is written in
  `docs/RENDEZVOUS-RELAY-API.md`; its open values/issues are in §10–§11.
  R10 added credit flow control and raised the default relay session cap to
  600,000,000 bytes. The physical 500 MB relay acceptance and operator capacity
  decision remain open.
