# Testing Strategy

## Layers
| Layer | Tool | What |
|---|---|---|
| Unit | pytest | pydantic message validation, key allowlist, filename sanitizer, token hashing, rate limiter/buckets, binary frame codec, config defaults |
| Integration | pytest-asyncio + a real WSS client against the in-process `aiohttp` server | handshake, auth failures, ping/RTT, input routing with **fake injectors**, pairing HTTP flow with fake clock |
| Security | pytest | the 18 tests in `SECURITY.md` §12, tagged and run in their respective milestones |
| Manual | checklist below | real phones/PC |
| Mobile | `flutter_test` + `flutter analyze` | protocol framing, pinning rejection, QR parsing, settings; Android debug APK builds |

## Automated CI and release workflows

`.github/workflows/ci.yml` runs:

- `server` (Linux): `ruff check`, `ruff format --check`, `mypy src`, web JS
  `node --check` for every `web/*.js`, full `pytest`, and `pip-audit` with the
  documented Pillow ignore.
- `server-windows` (Windows): full `pytest -q -k "not relay_500mb"` (all server
  tests except the 9-minute 500 MB relay upload, which runs in the Linux job).
- `mobile`: `flutter pub get`, `flutter analyze`, `flutter test`, debug APK
  build and debug APK artifact.
- `android-release-verify`: builds a release APK with a temporary CI-only
  keystore, then verifies it with `apksigner` and prints the certificate SHA-256
  fingerprint. It does not publish the artifact.
- `windows-package`: builds `PocketDesk.exe`, the Inno Setup installer and
  `SHA256SUMS.txt`, and uploads them.

`.github/workflows/release.yml` runs on `v*` tags. It validates the tag against
`server/pyproject.toml` and `mobile/pubspec.yaml`, builds Windows artifacts and
the signed Android APK from GitHub secrets, verifies the APK certificate,
generates SHA-256 checksums, and publishes a GitHub Release only after all
mandatory jobs pass. Missing signing secrets fail the workflow; a debug-signed
APK is never published.

Parsers also have deterministic mutation fuzz checks in
`server/tests/test_parser_fuzz.py` (message validation and binary codecs).

## Rules
- Injectors (`mouse`, `keyboard`, `media`) sit behind interfaces in `input/base.py`; tests use fakes — **tests must never move the real mouse or type into a real app**.
- Time-dependent logic (hello 5 s, ping 15 s, code TTL, lockout, backoff, adaptive-quality 3 s window) takes an injectable clock. Never `sleep()` in tests.
- Network tests bind to an ephemeral loopback port and use a freshly generated throwaway cert; never a real user config dir.
- Exception: `test_relay_session_over_non_loopback_interface` in `server/tests/test_relay_e2e.py` binds the relay to `0.0.0.0` and connects the PC and the phone side through the machine's primary non-loopback IPv4 address, so traffic uses a real outbound socket. It skips when no non-loopback IPv4 address exists. Limit: both sides are still on one host, so this does not cover NAT, a firewall, or two physical networks; run a manual two-network relay check before release.
- Coverage target **≥ 80%** on `auth/`, `protocol/`, `transport/`, and `files/` (sanitizer and hashing paths).
- Every protocol change requires updating `PROTOCOL.md` first and adding a matching test in the same commit.

## Dependency audit
CI runs `pip-audit` in the `server` job. It ignores `CVE-2026-137940`
(Pillow 13.0.0 ImageMath integer overflow) because Pillow 13.0.0 is the latest
release and no fixed release exists yet. PocketDesk does not call
`PIL.ImageMath`. This ignore needs the owner's recorded risk decision in
`THREAT-MODEL.md` §9.4; remove it in `.github/workflows/ci.yml` when a fixed
Pillow release is on PyPI and update the pinned version. Flutter packages are
locked in `mobile/pubspec.lock` but not scanned by an automated vulnerability
tool yet; this gap is listed in `THREAT-MODEL.md` §9.2.

## Latency measurement
Client sends `ping` with `n` = epoch ms; RTT = `now_ms - n` displayed in the UI. Record typical values (idle, streaming, gaming) in `docs/PERF.md`. Targets: RTT < 20 ms idle on 5 GHz Wi-Fi; input-to-cursor < 50 ms; screen view ≥ 10 fps at 1080p; PC CPU < 25% at defaults.

## Manual test checklist (before each release)
Log every failure in [`QA-BUG-TRACKER.md`](QA-BUG-TRACKER.md) with a `QA-NNN` id, build/commit, device and repro steps; update the status as fixes land. For the v1 LAN baseline before R1, use [`V1-REGRESSION.md`](V1-REGRESSION.md).
- [ ] Pair via QR on Android and iOS; web client fingerprint verification step works
- [ ] Wi-Fi drop 10 s and recover → auto-reconnect without re-pairing
- [ ] DHCP changes the LAN IP → new cert/QR generated and old pin rejected
- [ ] 5 wrong codes burn the code and lock the IP; 6th attempt → 429; code expires after 120 s
- [ ] Touchpad: move, tap, double-tap, drag, two-finger scroll, pinch; natural scrolling and sensitivity settings
- [ ] Typing with Unicode/emoji in Notepad; sticky modifier Ctrl+C; Win+D preset
- [ ] Screen view at 1080p and 4K; tap-to-click accuracy; long-press right click; monitor selection
- [ ] Media keys with Spotify/YouTube; slides in PowerPoint
- [ ] 500 MB file upload; hostile filename (`../../x.txt`, `payload.exe`, `CON.txt`)
- [ ] Panic hotkey disconnects clients and pauses the server; Resume works
- [ ] Revoked device can no longer connect; "Revoke all" works
- [ ] Tray indicator colours, "Controlled by <device>", streaming indicator
- [ ] Firewall prompt flow on a clean Windows install
- [ ] `packaging\build_windows.ps1` builds `dist\PocketDesk.exe` and the Inno Setup installer; packaged smoke covers bundled web, QR, WSS hello/caps, screen frame/ack and file upload
- [ ] Installer on a clean PC: UAC, private firewall rule, optional Start with Windows, uninstall removes app/shortcuts/rule but keeps `%APPDATA%\PocketDesk` and Received files
- [ ] Unsigned EXE/installer shows the expected SmartScreen warning
- [ ] Logs contain no token, code, or typed text

## R6 relay second-network test result

Ran on 2026-12-22 in the Linux dev VM (interface address `10.90.70.224`, not
loopback). The relay listened on `0.0.0.0`, the PC registered and connected
outbound to `http://10.90.70.224:<port>`, and the phone-side TLS client
connected to the same non-loopback address. `hello_v2` with a device-key
signature returned `hello_ok`. Result: passed. This proves the relay path
works over a real interface and outbound socket, not only loopback. A physical
two-network check (phone on cellular/other Wi-Fi, PC behind a home NAT) is
still a manual release check because it needs a hosted relay and a real phone.

## R6 relay exit-criteria tests

`server/tests/test_relay_exit.py` drives needed features through the relay
with a v2 device-key session:

- `test_relay_remote_control`: mouse move/click, key press and text reach the
  PC fake injectors.
- `test_relay_screen_frames`: `screen_start` returns `screen_info` and a
  binary JPEG screen frame that decodes to the expected bytes; ack and stop
  work.
- `test_relay_file_upload`: a multi-chunk file upload finishes with `file_ok`,
  the saved file matches the sent bytes and the PC receives the notification.

Ran on 2026-12-22 in the Linux dev VM: 4 passed, including early rejection
above the initial relay upload cap. These tests check the functional part of
the R6 exit criteria. They do not replace the manual release checks (hosted
relay across two real networks, NAT/firewall, threat model items 13-17 on the
deployed relay).

Layered pairing and approval limits are covered by
`server/tests/test_pairing_rate_limits.py`: per-source request buckets and
lockout, per-PC global bucket that excludes already-limited sources, relay
route id before device binding, authenticated device id after handshake (same
relay egress IP does not spread lockout), and close **4413** after repeated
abuse while locked out.

## R7 pairing and approval tests

`server/tests/test_r7_pairing.py` covers the R7 pairing/approval backend:
`pair_request`/`pair_ok` over the WebSocket end-to-end channel (key-only
device record, per-flow 6-digit code, single use, TTL, 5-attempt burn,
concurrent flows), `attended_only` vs `trusted_attended` records, pending
sessions on internet profiles, the `not_approved` gate, per-session approval
codes, wrong-code burn, lockout **4413**, and pending timeout **4401**. It also
checks that a pairing code and an approval code are never the same.

## R7 unattended session policy tests

`server/tests/test_r7_unattended.py` covers the unattended policy: default
limits (900 s idle, 7 days absolute) and refusal of zero limits; unattended
off by default and trust/permission sync plus persistence; configured session
limits; ping heartbeat does not extend idle (**4000**) or absolute expiry
(**4401**); `screen_ack`-only passive viewer closes after idle; accepted input
resets idle but the absolute limit still closes; no active desktop refuses
input and screen with `not_available` while status traffic works; turning
unattended off closes a live session **4401** within 2 s.

`server/tests/test_secure_desktop.py` covers the secure-desktop path on Linux
with fakes: desktop-state name mapping (`Default`, `Winlogon` signed in/sign-in,
`consent.exe` UAC, other, none), capability gating, locked state with and without
secure access, attended versus unattended policy on locked states, held-input
release and session retention across a transition, agent heartbeat state
updates, IPC session-handle rejection, secure capture requiring access, and
`screen_info` re-emission when geometry changes. It does not prove real Windows
secure-desktop capture or input; real Windows verifies that, the named-pipe
ACL and the installed service's LocalSystem launch.

`server/tests/test_agent_lifecycle.py` covers the agent transport and
lifecycle on Linux with fakes: the pipe DACL SDDL (LocalSystem and
Administrators only), Windows-only pipe listener guard, preference for the
named pipe and fallback to token-protected loopback TCP when pipe start fails,
owner-only IPC token file, the agent handshake (hello, ack, session handle,
heartbeat desktop update, request/response, wrong-token rejection, second-agent
rejection and reconnect after disconnect), command building, and the
LocalSystem supervisor (launch in the active session, wait when no session,
retry a failed launch, restart on exit, restart on session change and stop the
agent on shutdown). The supervisor tests are in
`server/tests/test_agent_supervisor.py`. The actual Windows pipe calls and
`CreateProcessAsUserW` launch still need a real Windows check.

## R7 PC UI, audit, revoke and Flutter flow tests

`server/tests/test_r7_devices_ui.py` covers:

- `AuditLog` JSON lines and secret-key filtering (no codes, tokens or typed
  text).
- Tray Devices helpers: trust label, last-seen format, permission actions and
  the unattended confirmation gate (cancel does nothing, confirm calls the
  action).
- `ServerSnapshot` device records (key-only digest, trust state), pairing-code
  creation and consumption, unattended and permission changes, and their audit
  events.
- Pairing code flow, pending-approval prompts in the snapshot, notifier
  callback, approval grant and audit without codes.
- Live revoke closes a v2 session **4401** in under 2 s, revoked id reconnect
  fails, `Revoke all` closes sessions and clears the store; file upload writes
  a `file_saved` audit event without file content.

Mobile: `mobile/test/pairing_approval_flow_test.dart` drives `pair_request`
with `pair_ok` over pinned TLS and checks that `pairV2` stores no bearer token.
It also checks `DeskClient` pending `hello_ok`, `approve_request`, wrong-code
`auth_failed` keeping credentials, `session_approved`, and `permission denied`
errors. `mobile/test/approval_screen_test.dart` covers the approval-code
screen. Manual release checks remaining: Windows tray visual check and a real
phone pairing/approval run.

## R7 live policy tests

`server/tests/test_r7_policy.py` covers the remaining permission policy cases:

- v2 permission denial for every feature (pointer, keyboard, media, system,
  screen, files) with `forbidden`/`permission denied`.
- Live permission change pushes `permissions` and `trust_changed`, blocks the
  next forbidden message and allows a newly granted permission at once.
- Removing `screen.view` stops an active stream and releases the streamer.
- Removing `files.upload` cancels the active upload, deletes its `.part` file
  and rejects the next chunk.
- v1 `system` keeps the server-capability rule.
- `trusted_unattended` without the `unattended` permission goes pending and
  gets `not_approved` until approved.

## R6 relay security and reliability hardening tests

Run on 2026-12-22 in the Linux workspace unless noted:

- `server/tests/test_relay.py` (4 passed): binary forwarding, header auth,
disconnect propagation, concurrent sessions.
- `server/tests/test_relay_hardening.py` (10 passed): oversized frame 4409,
idle timeout 4413, max relays, kill switch 503, duplicate PC replacement
4413, max PC sockets, byte rate, session byte cap, per-PC relay cap,
register rate limit.
- `server/tests/test_relay_security.py` (12 passed): bad signature, bad
route/fingerprint, stale timestamp, replayed registration nonce, token
expiry, wrong role, wrong route, token replay, unauthorized matching, old
query-token rejection, TLS enforcement and trusted-proxy mode, Host header
not trusted, payload validation/body cap, binary-only tunnel 4409, bounded
cache overflow with distinct full/replay errors, registration-nonce retention
after overflow, future-timestamp nonce retention through its validity window,
PC token replay after overflow, and runtime cleanup with bounded state.
- `server/tests/test_relay_client.py` (4 passed): PC registration, relay
fields in `/pair`, relay down leaves LAN v1 pairing and `/ws` working.
- `server/tests/test_relay_e2e.py` (6 passed): v2 handshake through relay,
v1/legacy rejected with LAN v1 still working, non-loopback outbound socket,
no plaintext marker in logs/relay state, phone reconnect after drop, relay
restart recovery with the same stable route id.
- `server/tests/test_relay_exit.py` (4 passed): remote control, screen frame,
multi-chunk file upload through relay, early `too_large` rejection above
`relay_session_max_bytes`.
- `mobile/test/relay_fallback_test.dart`, `relay_retry_test.dart`,
`relay_swap_test.dart` (3 passed): LAN fallback after relay failure, relay
attempted again after a LAN reconnect, header token and no query string on
`/relay/phone`, fake host key rejected 4426.

Replay-cache checks on 2026-12-22: `ruff check .`, `mypy src`, the 12
security tests, and all 317 server tests passed. `flutter analyze` and all
26 Flutter tests passed earlier in this R6 work.

R10 checks on 2026-12-22: the 500 MB credit-mode relay upload passed SHA-256
verification in 511 seconds. Peak process RSS stayed about 106 MiB. The test
paced at about 1 MB/s to respect the production 5 MB/s relay limit. Focused
credit, quota, protocol, rate-limit and Flutter uploader tests passed. Full
server and Flutter suites were rerun after the final client timeout change.
The hosted physical-device check and the local 500 MB/CPU rerun were skipped
by owner decision on 2026-12-22 and are recorded as waived for R10 completion.
Windows CI was not available in this Linux workspace.

Still open: hosted relay on two real networks with a physical phone (R6 exit
criterion), Windows CI run, and operator decisions in
`docs/RENDEZVOUS-RELAY-API.md` §10.

## R11 soak test

`server/tests/test_soak.py` is an opt-in stream soak. It skips in normal test
runs unless `POCKETDESK_SOAK_SECONDS` is set:

```bash
cd server && POCKETDESK_SOAK_SECONDS=1800 .venv/bin/python -m pytest tests/test_soak.py -s -q
```

It mixes pointer, key, tap and ping messages into a 15 fps changing screen
stream and fails on server ERROR logs, stuck input, a stalled stream or RSS
growth above 10% after warm-up. Ran on 2026-12-23 in the Linux dev VM:
1800 s, 26,488 frames, 14.7 fps, RSS 103.5 -> 105.8 MiB, 6.0% of one core,
zero errors. This uses fake capture and a loopback client; the 8-hour
unattended soak and physical-device/Windows checks remain manual.

## Local Windows verification (2026-12-25, `main` `59d689f`)

Run on the Windows 11 test host (Ryzen 5 5600G) after the QA-006–QA-011 fixes:

- `ruff check .`, `ruff format --check .`, `mypy src`: pass.
- `pip-audit --ignore-vuln CVE-2026-137940`: pass (documented unreachable
  Pillow advisory).
- `pytest -q -k "not relay_500mb"`: 382 passed, 1 skipped (`test_soak.py`,
  opt-in), 1 deselected. The full `pytest -q` suite including the 500 MB relay
  upload also passed on this host: 382 passed, 1 skipped in 9:39.
- `for f in web/*.js; do node --check "$f"; done`: pass for all 10 web scripts.
- `flutter analyze`: clean; `flutter test`: 35 passed.
- `flutter build apk --debug`: pass. `flutter build apk --release` with a
  temporary CI-only keystore: pass; `apksigner verify --print-certs` matched the
  keytool certificate SHA-256. Production secrets are still required for the
  actual release APK.
- `server/.venv/Scripts/python.exe tools/web_smoke.py`: 16 checks passed
  (pairing, rail drag+fling bound, screen start/frames, presets, tap, drag,
  two-finger tap/scroll, pinch zoom, loupe, stats, View mode, background pause,
  late `screen_info`, reconnect auto-resume/manual stop, no JS errors).
- `packaging/smoke_exe.py`: 5 checks passed against `dist/PocketDesk.exe`
  (bundled 12 assets, WSS auth gate 4401, config/cert/log hygiene, native
  status window + Quit).
- `tools/perf_pass.py`: Windows M8 numbers recorded in `docs/PERF.md`.
- Test-portability fixes on Windows: CRLF PEM fixture parsing in Flutter tests,
  `test_soak.py` no longer imports Unix-only `resource` (Windows RSS/CPU
  fallbacks), and `test_main.py` isolates the Windows single-instance mutex.
- Physical Android QA was attempted with a connected phone, but the device
  dropped off ADB before the live pairing pass; physical-device results remain
  manual and unrecorded.

## Failure-case coverage index
The security cases are enumerated in `SECURITY.md` §12 items 1–18 (with milestone tags): no-hello timeout, bad token, version mismatch, lockout, path traversal, bad key, oversized text frame, unknown binary type, oversized chunk → 4409, checksum mismatch, executable rejection, system gating, foreign IP, fingerprint mismatch, rate limits, panic, revocation, log hygiene.
