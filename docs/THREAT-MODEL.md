# Threat model — LAN + internet remote access

This extends `docs/SECURITY.md` (v1 LAN requirements). It is written before
implementation and must be revisited for each roadmap milestone in
`docs/ROADMAP-REMOTE.md`. Every mitigation marked **mandatory** is a release
gate, not a suggestion.

## 1. Assets

| Asset | Why it matters |
|---|---|
| PC control (mouse, keyboard, media, system actions) | Full user-level control of the Windows session |
| PC screen content | Confidential data, passwords, private documents |
| Files on the PC and received files | Integrity of the PC; disk space; accidental execution |
| Device identity private keys | Impersonation of a paired phone |
| Server identity key and TLS key | Impersonation of the PC; MITM |
| Pairing codes and pairing records | Joining the trusted device list |
| Trust/permission policy | Unattended access must not be silently enabled |
| Session and audit logs | Incident response without leaking secrets |
| Relay/rendezvous service | Availability and metadata exposure; must not become a control point |

## 2. Actors

1. **Unpaired attacker on the same LAN** — can scan, connect, flood.
2. **Unpaired internet attacker** — can hit rendezvous/relay, guess ids/codes.
3. **Malicious or compromised relay operator** — forwards bytes, can observe
   metadata, drop or replay connections.
4. **Stolen or lost phone** — has a paired device key/token and app data.
5. **Malicious paired device** — has valid credentials, sends hostile or
   excessive input/files/messages.
6. **Network attacker** — Wi-Fi MITM, DNS/relay redirection, packet capture.
7. **Local unprivileged user on the PC** — tries to control or read the
   agent/service state.
8. **Buggy client or server** — sends malformed frames, leaks memory, leaves
   stuck input.

## 3. Trust boundaries and data flow

```
Phone app  --(TLS 1.2+/pin, v2 auth)-->  Rendezvous (metadata/token only)
     |                                              |
     |--(direct LAN TLS or internet TLS)------------+--> Relay (opaque bytes)
     v
Windows Service  <--(named pipe, ACL, session handles)--> Interactive Agent
     |                                                       |
     +-- trusted-device store, policy, audit                 +-- screen capture, input injectors
```

- The **relay is outside the trust boundary for payload**. It must not see
  plaintext input, screen frames, files or device private keys.
- The **service** is the policy decision point. The **agent** enforces capture
  and input decisions but does not decide trust on its own.
- The **phone** is trusted for its own device key only; it cannot grant itself
  permissions beyond the PC's stored record.

## 4. Threats and mitigations

### 4.1 Identity and authentication

| ID | Threat | Mitigation | Verification |
|---|---|---|---|
| T-01 | Stolen bearer token grants permanent control | v2 device private key + challenge-response; short-lived session grants; unattended absolute and idle expiry (heartbeats excluded); device revoke. v1 token stays but is bound to LAN. | Replay and wrong-key tests; revoke closes session; idle/absolute expiry tests; stolen token without key cannot pass v2. **Mandatory** |
| T-02 | Device impersonation after reinstall | New install generates a new key pair and must re-pair; old device record is not reused silently. | Pairing binds public key; old key rejected after revoke. |
| T-03 | Server impersonation / MITM on internet | Pin server identity key/fingerprint obtained out of band (not just IP-bound cert); TLS end-to-end; device verifies the server handshake signature. Host identity verification is independent of the relay: a relay match, relay token or relay-supplied identity never counts. | Cert/key mismatch test on Flutter; relay-swap with wrong host key rejected (**4426**); browser blocked from internet mode. **Mandatory** |
| T-04 | Relay redirects connection to another device | Rendezvous binds session ids to device ids; end-to-end TLS; phone verifies the pinned host identity key and server signature independent of the relay; never trust relay for identity. | Test relay swap attempt and relay-supplied fake identity; expect close **4426**. **Mandatory** |
| T-05 | Replayed hello / nonce | Server nonce single-use, 10 s TTL; reject duplicates and stale signatures. | Unit/integration tests. |
| T-06 | Pairing code brute force or replay over internet | Approved rules: 6-digit code, 120 s TTL (default and maximum), single-use atomic consume, 5 wrong attempts burn the code, one code per flow, 5-minute lockout after 5 failures in 5 minutes. Layered rate limits: per flow, per source/route and 20 requests/min per PC globally, so one abusive source cannot exhaust the global limit for others. On the relay path, per-source limits key on route id and device id, not only the relay egress IP. Route ids are identity-derived and not secrets. | Existing pairing tests extended to internet path; code reuse, concurrent-flow, layered-limit and lockout tests. **Mandatory** |
| T-07 | Pairing code/trust record leaks to relay or logs | Code sent only inside end-to-end channel; relay logs no payload; no codes/tokens/typed text in logs; redaction test. | Log grep security test. **Mandatory** |

### 4.2 Authorization and policy

| ID | Threat | Mitigation | Verification |
|---|---|---|---|
| T-08 | Paired phone gets more than intended | Per-device permissions; least privilege defaults (`system` off, `unattended` off); a legacy token used through v2 `hello_v2` gets the least-privilege v2 set (not full v1 capabilities); server enforces on every message. | Tests for each permission denial and for legacy-token v2 least privilege. **Mandatory** |
| T-09 | Unattended access enabled without the owner's knowledge | Off by default; requires explicit PC-side action; turning it off closes live unattended sessions; visible indicator whenever a session is active; no hidden service mode; audit event. | Policy test + tray/indicator check. **Mandatory** |
| T-10 | Lost phone used for unattended access | Tray/PC device list with Revoke; revocation immediate (< 2 s) and persists; cannot be undone by phone. | Live revoke test. **Mandatory** |
| T-11 | Two clients fight for input / stuck keys | Single-controller rule for v2 sessions; `InputArbiter` releases all on session end/revoke/pause/agent crash; global input rate cap. | Multi-client conflict test; agent kill test. |
| T-12 | Permission change mid-session | Policy reconfigured at dispatch; caps pushed; forbidden messages rejected immediately; remove permission closes relevant stream; turning unattended off closes pending and live sessions. | Test toggling system/unattended during a session (`test_r7_policy.py`, `test_r7_unattended.py`). |
| T-31 | Heartbeat, flow-control or rejected traffic keeps a stale unattended session alive | Approved exact idle activity list (`PROTOCOL-V2.md` §4.1.1): only accepted user feature/control messages reset idle. `ping`/`pong`, `screen_ack`, server pushes, errors, rate-limited/forbidden messages and unknown types do not. Unattended limits cannot be disabled; pending sessions expire with the code TTL. An approved 900 s passive-viewer timeout applies in v2.0. | Idle tests with ping-only, screen_ack-only and rejected-message traffic; passive viewer closes after 900 s. **Mandatory** |

### 4.3 Transport and relay

| ID | Threat | Mitigation | Verification |
|---|---|---|---|
| T-13 | Relay reads or modifies traffic | Relay forwards opaque end-to-end TLS bytes as binary WebSocket frames only (text or unknown frames close 4409). It never terminates inner TLS, never holds a TLS certificate private key, server identity key, device keys, pairing codes or session keys, and never parses frames or protocol versions. Integrity comes from end-to-end TLS; metadata is minimised to routing ids, token ids, timing, byte counts and close reasons. Tokens travel only in the Authorization header, not URLs. | Relay-byte, log and process-memory inspection test with a known plaintext marker; header/URL redaction test. **Mandatory** |
| T-14 | Relay/rendezvous abused for DoS or scanning | Registration proves possession of the PC server identity key; signed short-lived role/route-bound tokens with expiry and single-use jti; TLS required for public deployment; bounded rate/replay/nonce caches and socket/relay counters; per-source, per-route and global rate limits; max message/frame-rate/byte/session/idle limits; slow-receiver send timeout; global kill switch; no open proxy behaviour; Host header never used for URLs. | `test_relay_security.py`, `test_relay_hardening.py`: bad signatures, expiry/replay, query-token rejection, TLS enforcement, Host header safety, bounded state, abuse limits, frame-rate and send-timeout tests, kill-switch test. **Mandatory** |
| T-15 | Public exposure of PC listener | v2.0 internet uses outbound relay/rendezvous only; no public inbound listener or firewall rule. LAN listener keeps private-source filter. Direct path is post-MVP: needs a separate ADR and may use a temporary NAT mapping from outbound traffic, never a permanent public listener; same TLS/v2 auth and relay fallback. | Network test; default config inspection. **Mandatory** |
| T-16 | Amplification through relay | Relay enforces a 1 MiB frame guard, 1000 frames/s cap, 5 MB/s byte rate, configurable session byte cap (600,000,000 by default after R10), slow-receiver send timeout and binary-only forwarding; it never expands traffic. Endpoints enforce protocol caps (64 KiB text, 65,536 B legacy chunk, 256 KiB credit chunk/window, 512 KiB screen JPEG). Oversized relay uploads above `Settings.relay_session_max_bytes` are rejected early with `too_large`. | Oversized/text/frame-rate/byte-rate/session-cap tests through relay path; slow-receiver timeout test; early upload-cap test; R10 credit tests. |
| T-17 | Silent downgrade to plaintext, v1 or legacy auth | TLS 1.2+ mandatory, prefer 1.3; no plaintext fallback. Transport profile comes from the server listener or relay tunnel, not a client claim. Internet profiles accept only v2 `hello_v2` with a device-key signature; v1 `hello` and legacy tokens get close **4403**. A v2 client with a device key requires `v = 2` and `device_key` in the challenge and closes **4402** otherwise; it never retries with v1 or a token. Legacy tokens are LAN-only and never unattended. Version is fixed per connection; a second handshake fails. The relay cannot alter the encrypted handshake. | Downgrade tests: v1/legacy over relay, challenge without `device_key`/v2, stored-key client refuses LAN fallback, second handshake, pin mismatch **4426**. **Mandatory** |

### 4.4 Input, screen, files

| ID | Threat | Mitigation | Verification |
|---|---|---|---|
| T-18 | Hostile input messages cause injection or crashes | Strict pydantic validation, key allowlist, typed ranges, per-type rate limits, injection exceptions contained; no logging of typed text. | Existing protocol/rate-limit tests; fuzz parser. |
| T-19 | Screen capture or input leaks lock screen/UAC content, or works with no active desktop | Secure-desktop, lock-screen, sign-in and UAC support is provided through the service/agent path: the agent detects `active`/`locked`/`sign_in`/`secure`/`none`, requires LocalSystem access in the active console session to open and switch to the Winlogon desktop, and reports state over authenticated IPC. Without that access, and for unattended sessions on non-active states, screen/input return `not_available`. No desktop means `not_available`. A transition releases held input and keeps an authorized session; no unlock or bypass; screen indicator always shown. | `test_secure_desktop.py`, `test_r7_unattended.py` on Linux with fakes; secure-desktop capture/input still needs real Windows 10/11 verification. |
| T-20 | Screen stream saturates CPU/memory | Shared capture per monitor; drop frames when send buffer high; frame cap; idle detection; bounded per-session encoder queue; 30-min soak. | Perf/soak tests. |
| T-21 | Malicious file path/filename escapes `Received/` | Existing sanitizer and resolve check; reject reserved names, control/bidi chars; no overwrite via hard-link collision logic. All `SECURITY.md` §12 cases stay. | Existing tests; add relay-path test. **Mandatory** |
| T-22 | Disk exhaustion by many uploads | Total/per-device quota, free-disk floor, per-PC concurrency limit, `max_file_size_bytes`; full declared sizes are reserved and rejected early at `file_begin` with `too_large`. Device totals track current owned files and are reconciled after deletion. Abandoned uploads expire after `file_transfer_idle_timeout_s` (default 300 s), deleting `.part` files and releasing reservations. | `test_files.py` quota, persistence, deletion, disk-floor and idle-expiry tests. |
| T-23 | Executable or malware delivered | Extension blocklist (already present) is a speed bump only; keep user-visible Received folder, never auto-open files; document that antivirus is not included. | Manual check; no auto-run code. |
| T-24 | File transfer stuck/lost on disconnect | Partial `.part` deleted on disconnect/cancel/checksum mismatch; journal cleanup on service start; resume (later) verifies offset. | Existing tests + crash-recovery test. |

### 4.5 Endpoint and local threats

| ID | Threat | Mitigation | Verification |
|---|---|---|---|
| T-25 | Local user reads agent/service secrets | Secrets in owner-ACL config dir; named pipe ACL limited to LocalSystem and Administrators, with first-instance creation and remote clients rejected; shared IPC token in a restricted ProgramData file; device private keys in Keystore/Keychain; no secrets in logs or crash reports. | Permission inspection tests; log grep; pipe ACL check on Windows (manual). **Mandatory** |
| T-26 | Service/agent local IPC spoof | Pipe authenticate with session handles; service validates every request against policy; agent never accepts network connections; input/screen commands carry session id. | Local IPC fuzz/negative tests. |
| T-27 | Agent crash leaves keys/buttons pressed | Agent releases held input on shutdown and fail-safe; service closes sessions and releases remote grants when the pipe drops. | Kill-agent test. **Mandatory** |
| T-28 | Panic/pause bypass or loss after restart | Panic disconnects all and disables WS/pair/relay; pause state persisted or clearly surfaced; only local PC action resumes. | Existing panic tests extended to service/relay. |
| T-29 | Update/dependency supply chain, weak crypto choice | Pinned versions, `pip-audit`, Flutter pub lockfile audit in CI, no auto-update phone-home; new dependencies need approval/ADR. Crypto and key-storage dependencies are evaluated before adoption (maintenance, licence, audit, native footprint); never implement custom cryptography. | CI check; ADR/milestone note records the evaluated dependency. |
| T-30 | Telemetry or metadata leak | No analytics/telemetry. Rendezvous/relay record only essential connection metadata, short retention, documented. | Config/code review. |

## 5. Residual risks and accepted limits (to date)

- A fully compromised Windows account can read the agent's memory and injected
  input. No software can prevent that; document it.
- Elevated/UAC windows, the Windows lock screen, sign-in screen and secure
desktop are required product features. They are not reachable from a
normal-user agent alone; they require the Windows service plus interactive
agent architecture, and the agent must run as LocalSystem in the active console
session. That secure-desktop implementation, automatic LocalSystem agent
launch and named-pipe IPC are in the code and covered by Linux tests with
fakes, but real Windows 10/11 verification is still open. Unattended sessions
still require an unlocked desktop. Unattended mode never unlocks or bypasses
Windows security boundaries.
- The relay sees traffic patterns, byte counts and timing, even when payload
  is encrypted. Metadata protection (padding) is not planned for initial
  phases.
- A malicious paired device with `files.upload` can send legal files of allowed
  size and type; extension blocking is not malware scanning.
- The web client on LAN remains weaker than Flutter (bearer token in
  `localStorage`, manual fingerprint check). It is not supported over the
  internet.
- Unattended time limits and fresh re-authentication protect stale sessions,
  not a stolen unlocked phone that still holds the device key. Revoke the
  device from the PC to stop access.
- Windows-only support remains for the server; macOS/Linux agents are later.

## 6. Required security tests for the next phase

Add to the existing `SECURITY.md` §12 suite:

1. v2 handshake: bad signature, unknown device id, expired/replayed nonce,
   revoked device key; legacy token and v1 `hello` rejected on internet with
   **4403**; v2 client refuses a challenge without `v = 2`/`device_key` and
   never downgrades; stored-key client does not take the LAN legacy fallback.
2. Attended internet pairing and approval: wrong code lockout, expired code,
   code not reusable, concurrent flows use separate codes, 5-attempt burn,
   per-route/device and global rate limits, 5-minute cooldown, pairing through
   relay with no code in relay logs.
3. Unattended toggle off by default; permission denial for each feature;
   policy change and turning unattended off close/stops the affected action;
   idle and absolute expiry close sessions. Exact idle list: input, screen
   control and file chunks reset idle; ping, screen_ack, server pushes and
   rejected messages do not. Reconnect re-authenticates; pending approval
   closes after code TTL. Absence of an active desktop refuses screen/input.
4. Revoke live device over relay: session closes in < 2 s, relay stream
   stops, re-connect fails.
5. Relay sees no plaintext marker in a control/screen/file session; relay
   never terminates TLS or holds endpoint keys; host identity verification
   rejects a relay swap or relay-supplied identity independent of the relay;
   relay enforces signed token expiry/replay, registration proof, TLS and
   header-only tokens, binary-only frames, byte/frame limits, idle cleanup,
   bounded state, concurrency safety, stale-socket replacement, phone
   reconnect, relay restart recovery, and LAN still works when relay is down.
6. Service/agent pipe: unauthenticated or wrong-session pipe client rejected;
   killing agent releases held input and closes sessions.
7. File quotas, free-disk floor and per-PC concurrency limit.
8. Lock-screen/secure desktop, sign-in or no active desktop: without
   secure-desktop access, and for unattended sessions and no active desktop,
   screen/input return `not_available`; a transition releases held input and
   keeps an authorized session; no unlock or bypass occurs.
9. Logs contain no token, pairing code, typed text or file content across
   all new paths.
10. Dependency audit passes for server and mobile lockfiles.

## 7. Review triggers

Re-review this model when any of these change: a new transport, a new
dependency that handles identity/video/networking, a hosted service, account
system, PC→phone files, clipboard sync, or any change to who can approve
unattended access.

## 8. R11 threat-model review checklist (draft, 2026-12-23)

**Status:** draft for human review. This document is **not signed off**. Only
a person can sign off. Record the result in §9.4.

This checklist checks the mitigations in §4 against the code and tests on
`main`, and records the limits that remain. It does not replace the manual
release gates in `docs/ROADMAP-REMOTE.md` (R11).

### 8.1 How to review

1. Pick the commit to review (for example the `main` tip that you intend to
   release).
2. Confirm the CI run for that commit is green in all jobs: `server`,
   `server-windows`, `mobile`, `android-release-verify` and `windows-package`
   (`.github/workflows/ci.yml`).
3. For each item below, read the evidence listed. Mark it pass only when you
   saw the evidence. Do not tick an item that needs a physical phone, a
   Windows desktop or a hosted relay unless you ran it yourself.
4. When an item fails or you accept the risk as is, write a waiver in §9.4
   with the reason and the review date.
5. Record the result in the sign-off table (§9.4).

### 8.2 Scope and inputs

- [ ] Reviewed commit recorded in §9.4.
- [ ] `docs/SECURITY.md`, `docs/PROTOCOL.md`, `docs/PROTOCOL-V2.md`,
  `docs/ROADMAP-REMOTE.md` and ADRs 0001–0008 agree with the code.
- [ ] `docs/TESTING.md` describes the test commands that were used as evidence.
- [ ] `docs/PERF.md` numbers are the measured ones (30-minute stream soak is
  recorded; the 8-hour unattended soak is still open, see §9.1).
- [ ] No new transport, account system, hosted service, dependency for
  identity/networking/video, or change to who can approve unattended access was
  added without an ADR and human approval.

### 8.3 Threat checks

Mark each item `pass`, `fail` or `waived` in §9.4. Items marked **(M)** are
mandatory release gates.

| ID | Review check | Evidence to read |
|---|---|---|
| T-01 (M) | A stolen token without the device key cannot open a v2 session. Revoke closes live sessions. Unattended absolute and idle expiry work and heartbeats do not extend them. | `server/tests/test_v2_handshake.py`, `test_auth.py`, `test_r7_unattended.py`, `test_r7_devices_ui.py`; `auth/`, `session/` code. |
| T-02 | A reinstalled phone makes a new key and must pair again. A revoked key stays rejected. | `test_v2_handshake.py`, `test_r7_devices_ui.py`. |
| T-03 (M) | The phone pins the PC host identity key. A relay-supplied identity never counts. A wrong host key closes **4426**. The browser cannot use internet mode. | `mobile/test/relay_swap_test.dart`, `mobile/test/pinning_test.dart`, `test_v2_handshake.py`, `docs/adr/0003-internet-transport.md`. |
| T-04 (M) | Relay redirect or swap cannot make the phone trust a fake PC. | Same as T-03, plus `test_relay_security.py`. |
| T-05 | Server nonce is single-use, expires after 10 s, and a replayed or stale signature is rejected. | `test_v2_handshake.py`. |
| T-06 (M) | Pairing code rules hold: 6 digits, 120 s TTL, single use, 5-attempt burn, one code per flow, 5-minute lockout. Rate limits are layered (per source/route/device and per PC). On the relay path, limits key on route id and device id, not only the relay IP. | `test_r7_pairing.py`, `test_pairing_rate_limits.py`, `test_auth.py`. |
| T-07 (M) | Pairing codes, tokens and typed text do not appear in relay logs or server logs. | `test_relay_security.py`, `test_r7_devices_ui.py`, `test_security_fixes.py`. |
| T-08 (M) | Each device gets only its stored permissions. Least privilege is the default. A legacy token through `hello_v2` gets the least-privilege v2 set. The server checks on every message. | `test_v2_handshake.py`, `test_r7_policy.py`. |
| T-09 (M) | Unattended is off by default, needs a PC-side action, shows an indicator, writes an audit event, and turning it off closes live unattended sessions. | `test_r7_unattended.py`, `test_r7_devices_ui.py`; tray check on Windows (manual). |
| T-10 (M) | Revoke closes a live session in under 2 s, survives restart, and cannot be undone from the phone. | `test_r7_devices_ui.py`, `test_devices.py`. |
| T-11 | One controller rule holds. Input is released on session end, revoke, pause and agent crash. | `test_input.py`, `test_ws.py`, `test_service_agent.py`. |
| T-12 | Permission changes apply at once. Removing a permission stops the related stream or upload. Turning unattended off closes pending and live sessions. | `test_r7_policy.py`, `test_r7_unattended.py`. |
| T-31 (M) | Only accepted user messages reset idle. Ping, `screen_ack`, server pushes, errors and rejected messages do not. The 900 s passive-viewer timeout applies. | `test_r7_unattended.py`. |
| T-13 (M) | The relay forwards only binary frames and never holds endpoint keys or reads plaintext. A plaintext marker does not appear in relay bytes, logs or memory. Tokens travel only in the Authorization header. | `test_relay_security.py`, `test_relay_e2e.py`, `test_relay_exit.py`. |
| T-14 (M) | Registration needs proof of the PC identity key. Tokens are signed, short-lived, role/route-bound and single-use. TLS is required for public deployment. State caches are bounded. Limits, send timeout and kill switch work. Host header is never used for URLs. | `test_relay_security.py`, `test_relay_hardening.py`; `relay/` code. |
| T-15 (M) | Internet mode uses outbound relay connections only. No public inbound listener or firewall rule. The LAN listener keeps the private-source filter. | `test_network.py`, `test_relay.py`; default config in `server/src/pocketdesk/config.py`. |
| T-16 | Relay and endpoint size, rate and session caps hold. Slow receivers are closed on send timeout. Oversize uploads are rejected early. | `test_relay_hardening.py`, `test_relay_exit.py`, `test_files.py`. |
| T-17 (M) | Internet profiles refuse v1 `hello` and legacy tokens (**4403**). A v2 client refuses a challenge without `v = 2`/`device_key` (**4402**) and never falls back to v1 or a token. A second handshake fails. TLS 1.2+ only. | `test_v2_handshake.py`, `test_relay_security.py`, `mobile/test/relay_fallback_test.dart`, `test_relay_exit.py`. |
| T-18 | Input messages use strict validation, a key allowlist, typed ranges and per-type rate limits. Injection errors are contained. Typed text is never logged. Deterministic mutation fuzz checks cover the message and binary parsers. | `test_protocol.py`, `test_parser_fuzz.py`, `test_rate_limit.py`, `test_security_fixes.py`, `test_input.py`. |
| T-19 | Desktop state is detected and reported. Without secure-desktop access, and for unattended sessions on locked/secure/sign-in states, screen and input return `not_available`. Transitions release held input and keep the session. No unlock happens. A screen indicator is always shown. | `test_secure_desktop.py`, `test_screen.py`, `test_r7_unattended.py`; real Windows secure-desktop check (manual). |
| T-20 | Capture is shared per monitor, frames drop under backpressure, input and encoder queues are bounded, and the 30-minute stream soak is clean. | `test_soak.py`, `test_screen.py`, `test_idle.py`, `test_cursor.py`, `docs/PERF.md`. |
| T-21 (M) | Path and filename sanitizer rejects traversal, reserved names and control/bidi characters. No overwrite through hard-link collision handling. | `test_files.py`, `test_security_fixes.py`. |
| T-22 | Per-device and total quotas, free-disk floor, per-PC concurrency and full-size reservation work. Abandoned transfers expire and release space. | `test_files.py`, `test_relay_hardening.py`. |
| T-23 | Extension blocklist is present. Files are never auto-opened. The docs say no antivirus is included. | `test_files.py`; `docs/USER_GUIDE.md` (manual check). |
| T-24 | Partial files are deleted on disconnect, cancel or checksum mismatch. Journal cleanup works on start. | `test_files.py`, `test_ws.py`. |
| T-25 (M) | Secrets live in the owner-ACL config dir and in Android Keystore. No secrets in logs or crash reports. | `test_security_fixes.py`, `docs/SECURITY.md`; file ACL check on Windows (manual). |
| T-26 | Agent IPC prefers an ACL-restricted named pipe and falls back to token-protected loopback TCP. Both require the shared token and a per-connection session handle on heartbeats and commands; a second agent is rejected. The service checks policy. The agent accepts no network connections. | `test_service_agent.py`, `test_secure_desktop.py`, `test_agent_lifecycle.py`; named-pipe ACL and Windows launch check (manual). |
| T-27 (M) | Agent crash, shut-down or service stop terminates the agent and releases held input. The service closes sessions when the IPC connection drops. | `test_service_agent.py`, `test_agent_lifecycle.py`; agent-kill check on Windows (manual). |
| T-28 | Panic disconnects all and disables WS, pair and relay. Pause and resume need a local PC action. | `test_main.py`, `test_ws.py`, `test_tray.py`; tray/panic hotkey check on Windows (manual). |
| T-29 | Dependency versions are pinned. `pip-audit` runs in CI. New crypto, key-storage or video dependencies have an approved ADR. See the audit exceptions in §9.1 and the Flutter package scan gap in §9.2. | `.github/workflows/ci.yml`, `server/pyproject.toml`, `mobile/pubspec.lock`, `docs/adr/`. |
| T-30 | No analytics or telemetry. Relay and rendezvous keep only essential metadata with short retention. | `test_relay_security.py`; code review of `relay/`. |

### 8.4 Cross-cutting checks

- [ ] No log line writes a token, pairing code, typed text or file content on
  any new path (grep the log tests and `auth/audit.py`).
- [ ] `pip-audit` passes in CI. The only ignore is `CVE-2026-137940`, and the
  reviewer confirmed that Pillow 13.0.0 is still the latest release with no
  fixed version, and that PocketDesk still does not use `PIL.ImageMath`.
- [ ] The docs say what is not verified yet (hosted two-network relay check,
  physical-device QA, clean Windows install, 8-hour unattended soak).
- [ ] Each open item in §9.2 is closed or has a waiver in §9.4.
- [ ] The R11 manual gates in `docs/ROADMAP-REMOTE.md` are done or waived
  with a recorded reason. A threat-model sign-off alone does not close R11.

### 8.5 Decision

Fill in §9.4: `approved`, `approved with waivers`, or `rejected`. If the
result is `approved` while any R11 manual gate is open, write that the
approval covers the model only and that R11 stays open until those gates pass.

## 9. R11 residual-risk notes and sign-off

### 9.1 Residual risks and accepted limits

These extend §5. Each risk is accepted for R11 only with the stated reason.
The reviewer confirms or changes each row in §9.4.

| Risk | Why it is accepted now | Revisit when |
|---|---|---|
| A relay operator can see traffic timing, byte counts, route ids and token ids, though not payload. | The relay forwards opaque end-to-end TLS bytes. Metadata padding is not planned for initial phases. | Metadata protection is added, or a hosted relay is chosen with stricter requirements. |
| The web client keeps its bearer token in `localStorage` and needs a manual fingerprint check. | It is a secondary LAN client only and is refused on internet profiles. | The web client gains internet support or the token storage changes. |
| Uploaded files are not malware-scanned. The extension blocklist is only a speed bump. | Scanning needs an engine dependency and licence decision. Files are never auto-opened and the Received folder is visible. | A malware-scan dependency is approved, or files become auto-opened/executed. |
| A stolen, unlocked phone that still holds a device key can control the PC until the device is revoked. | Unattended idle, absolute expiry and active-desktop checks limit the window, but they cannot know who holds the phone. | Phone-side app lock or re-authentication is added. |
| UAC, the secure desktop and the lock screen require the service/agent secure-desktop architecture and LocalSystem agent access in the active console session. | Windows security boundary. The state model, policy, input-desktop switch, automatic LocalSystem launch and ACL-restricted named-pipe IPC are implemented and tested with fakes; real Windows verification is still open. Unattended mode does not bypass it. | The secure-desktop path passes real Windows 10/11 tests and the installed service launches the agent with the required token. |
| `pip-audit` ignores `CVE-2026-137940` (Pillow 13.0.0 `ImageMath`). | Pillow 13.0.0 is the latest release with no fix yet, and PocketDesk does not call `PIL.ImageMath`. | A fixed Pillow release is on PyPI, or PocketDesk starts to use `ImageMath`. Remove the ignore then. |
| Relay host identity, two-network routing and the swap rejection are proven only on one host (in-process or non-loopback socket), not on the public internet. | It needs a hosted relay and a real phone. This is an open R11 manual gate. | The hosted relay two-network check runs, or the owner waives it in writing. |
| The local soak is 30 minutes of stream and input. The 8-hour unattended soak with idle expiry and reconnect cycles is not run. | It needs a long unattended run on real hardware. This is an open R11 manual gate. | The 8-hour soak runs and is recorded in `docs/PERF.md`. |
| Android release signing and physical-device QA are not done. | Needs a signing key and a real phone. Open R11 manual gate. | Signed release APK is tested on a phone. |
| Windows 10/11 clean-machine install/uninstall is not done. | Needs a clean Windows machine. Open R11 manual gate. | Clean-machine test passes and is recorded. |

### 9.2 Open gaps to close or waive before sign-off

These are weak spots in the evidence, not accepted risks yet. The reviewer
closes each item or records a waiver in §9.4.

- [x] **No fuzz target for the message parser.** Closed on 2026-12-23 by
  `server/tests/test_parser_fuzz.py` (deterministic mutation fuzz for message
  validation and binary codecs). The reviewer confirms the evidence.
- [ ] **No automated vulnerability scan for Flutter packages.** T-29 mentions a
  pub lockfile audit in CI, but `.github/workflows/ci.yml` does not run a
  package vulnerability scanner. Versions are pinned in `mobile/pubspec.lock`.
  Decide: add a scan step, or record the waiver.
- [ ] **The Windows CI job runs a subset of tests.** On 2026-12-23 the job was
  expanded to cover protocol, auth, WS, files, security fixes, service/agent,
  tray, packaging, config, rate limits, relay hardening/security and v2
  handshake tests. On 2026-12-24 the secure-desktop, agent lifecycle and agent
  supervisor test files were added to the same job. Secure-desktop, agent-kill,
  pipe ACL and tray visual checks still need Windows hardware or a Windows CI
  result; the reviewer confirms the latest CI run.
- [ ] **No hosted deployment exists.** Relay hosting provider, domain, owner,
  budget, persistent signing key and kill-switch admin are still undecided
  (`docs/RENDEZVOUS-RELAY-API.md` §10–§11). The hosted relay gate stays open
  until a person makes those decisions and runs the test.
- [ ] **Agent-kill, pipe ACL, secure-desktop and tray indicator checks** are
  manual on Windows. Record them in `docs/TESTING.md` or in the sign-off
  waivers after a run.

### 9.3 Release-readiness notes added on 2026-12-23 (not sign-off)

These notes record work done before sign-off. They do not close any R11 gate
and do not pre-fill §9.4.

- Android release signing configuration now requires an external keystore and
  fails release builds without it; the tag release workflow uses GitHub secrets
  and verifies the APK certificate. No production keystore was available in the
  preparation environment, so no production-signed APK exists yet.
- Windows CI now includes packaging and a broader test set; the tag release
  workflow builds EXE, installer and checksums. These are CI changes; they need
  a green run to count as evidence.
- The relay retry bug was fixed so a failed local bridge connection raises and
  keeps exponential backoff (`test_relay_client.py` regression tests).
- M8 web/Flutter features were implemented and automated model/widget tests
  pass locally, but browser and physical-device QA are still open.
- The 8-hour unattended soak, hosted two-network relay check, clean Windows
  10/11 install/uninstall, physical Android QA and human sign-off remain open.

### 9.4 Sign-off record

Fill this table once. Do not pre-fill a result.

| Field | Value |
|---|---|
| Reviewed commit / tag | |
| CI run (server, server-windows, mobile) | |
| Reviewer name | |
| Review date | |
| Threat-model version (commit of this file) | |
| Decision (`approved` / `approved with waivers` / `rejected`) | |
| Conditions or follow-up items | |

Waivers (one row per failed or waived check or gap):

| ID | Reason | Owner | Review-by date |
|---|---|---|---|
| | | | |

Statement to sign:

> I reviewed the threats T-01 to T-31, the cross-cutting checks in §8.4 and the
> residual risks and gaps in §9. Every item is marked pass, fail or waived
> above. I did not tick any check that needs hardware unless I ran it myself.
> This sign-off covers the threat model for the commit named above. The open
> R11 manual gates in `docs/ROADMAP-REMOTE.md` are not closed by this sign-off
> unless this record says they passed.

| Signed by | Signature or GitHub review link | Date |
|---|---|---|
| | | |
