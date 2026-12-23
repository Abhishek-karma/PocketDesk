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
| T-19 | Screen capture or input leaks lock screen/UAC content, or works with no active desktop | Secure-desktop and active-desktop detection reject screen/input with `not_available`; no capture or input while locked or with no signed-in desktop; no lock-screen unlock; screen indicator always shown. | Secure-desktop/no-active-desktop tests (manual on Windows for secure desktop). |
| T-20 | Screen stream saturates CPU/memory | Shared capture per monitor; drop frames when send buffer high; frame cap; idle detection; bounded per-session encoder queue; 30-min soak. | Perf/soak tests. |
| T-21 | Malicious file path/filename escapes `Received/` | Existing sanitizer and resolve check; reject reserved names, control/bidi chars; no overwrite via hard-link collision logic. All `SECURITY.md` §12 cases stay. | Existing tests; add relay-path test. **Mandatory** |
| T-22 | Disk exhaustion by many uploads | Total/per-device quota, free-disk floor, per-PC concurrency limit, `max_file_size_bytes`; full declared sizes are reserved and rejected early at `file_begin` with `too_large`. Device totals track current owned files and are reconciled after deletion. Abandoned uploads expire after `file_transfer_idle_timeout_s` (default 300 s), deleting `.part` files and releasing reservations. | `test_files.py` quota, persistence, deletion, disk-floor and idle-expiry tests. |
| T-23 | Executable or malware delivered | Extension blocklist (already present) is a speed bump only; keep user-visible Received folder, never auto-open files; document that antivirus is not included. | Manual check; no auto-run code. |
| T-24 | File transfer stuck/lost on disconnect | Partial `.part` deleted on disconnect/cancel/checksum mismatch; journal cleanup on service start; resume (later) verifies offset. | Existing tests + crash-recovery test. |

### 4.5 Endpoint and local threats

| ID | Threat | Mitigation | Verification |
|---|---|---|---|
| T-25 | Local user reads agent/service secrets | Secrets in owner-ACL config dir; named pipe ACL to service/user; device private keys in Keystore/Keychain; no secrets in logs or crash reports. | Permission inspection tests; log grep. **Mandatory** |
| T-26 | Service/agent local IPC spoof | Pipe authenticate with session handles; service validates every request against policy; agent never accepts network connections; input/screen commands carry session id. | Local IPC fuzz/negative tests. |
| T-27 | Agent crash leaves keys/buttons pressed | Agent releases held input on shutdown and fail-safe; service closes sessions and releases remote grants when the pipe drops. | Kill-agent test. **Mandatory** |
| T-28 | Panic/pause bypass or loss after restart | Panic disconnects all and disables WS/pair/relay; pause state persisted or clearly surfaced; only local PC action resumes. | Existing panic tests extended to service/relay. |
| T-29 | Update/dependency supply chain, weak crypto choice | Pinned versions, `pip-audit`, Flutter pub lockfile audit in CI, no auto-update phone-home; new dependencies need approval/ADR. Crypto and key-storage dependencies are evaluated before adoption (maintenance, licence, audit, native footprint); never implement custom cryptography. | CI check; ADR/milestone note records the evaluated dependency. |
| T-30 | Telemetry or metadata leak | No analytics/telemetry. Rendezvous/relay record only essential connection metadata, short retention, documented. | Config/code review. |

## 5. Residual risks and accepted limits (to date)

- A fully compromised Windows account can read the agent's memory and injected
  input. No software can prevent that; document it.
- Elevated/UAC windows and the secure desktop cannot be controlled or
  captured by a normal-user agent. Unattended mode does not bypass Windows
  security boundaries.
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
8. Lock-screen/secure desktop or no active desktop: screen/input return
   `not_available`; no unlock occurs.
9. Logs contain no token, pairing code, typed text or file content across
   all new paths.
10. Dependency audit passes for server and mobile lockfiles.

## 7. Review triggers

Re-review this model when any of these change: a new transport, a new
dependency that handles identity/video/networking, a hosted service, account
system, PC→phone files, clipboard sync, or any change to who can approve
unattended access.
