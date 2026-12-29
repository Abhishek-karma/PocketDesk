# Threat model — LAN phone remote

Scope: PocketDesk v1. One Android (Flutter) app and one Windows server running
as a normal-user tray app, connected over the same private LAN. No internet
relay, no unattended access, no browser client, no cloud account.

## 1. Assets

| Asset | Why it matters |
|---|---|
| PC control (mouse, keyboard, media, system actions) | Full user-level control of the Windows session |
| PC screen content | Confidential data, passwords, private documents |
| Files on the PC and received files | Integrity of the PC; disk space; accidental execution |
| Device identity private keys | Impersonation of a paired phone |
| Server identity key and TLS key | Impersonation of the PC; MITM |
| Pairing codes and pairing records | Joining the device list |
| Permission policy | Least-privilege access per device |
| Session and audit logs | Incident response without leaking secrets |

## 2. Actors

1. **Unpaired attacker on the same LAN** — can scan, connect, flood.
2. **Network attacker on the path** — MITM / ARP spoofing / rogue AP.
3. **Stolen or lost phone** — has a paired device key/token and app data.
4. **Malicious paired device** — has valid credentials, sends hostile or
   excessive input/files/messages.
5. **Local process or user on the PC** — can read files allowed by the user.
6. **Hostile uploaded file name or content.**

## 3. Trust boundaries and data flow

- **Phone ↔ PC:** one TLS listener on port 8765 (HTTPS `/pair`, WSS `/ws`),
  private/loopback sources only, certificate pinned by the app; v2 device-key
  signature over a server nonce; TLS stays on the LAN.
- **PC local:** config dir (TLS cert/key, `server_identity.key`, `devices.json`,
  `audit.log`, settings) and `Received/` — owner-only permissions.
- **Phone local:** device private key in secure storage; paired endpoint,
  certificate pin and server identity pin in secure storage.
- **Tray UI ↔ server:** in-process actions (Devices list, Disconnect, Revoke,
  Revoke all, Pause/Resume, Show pairing QR/code); no network admin channel.

## 4. Threats and mitigations

### 4.1 Identity and authentication

| Threat | Mitigation |
|---|---|
| T-01 Brute-forcing the pairing code | 6-digit one-time code, 120 s TTL/max, single-use atomic consume, 5 wrong attempts burn the code, per-source lockout (5 failures / 5 min → 5 min), global 20 requests/min per PC, close 4413 after repeated abuse. |
| T-02 MITM / rogue server / sniffing | TLS 1.2+ (prefer 1.3) on the single port; app pins the certificate fingerprint and v2 server identity fingerprint; no plaintext fallback. |
| T-03 Stolen or lost phone | PC tray revoke removes the device record and closes live sessions (4401, < 2 s); revoked device fails `auth_failed` on next connect; "Revoke all" available. |
| T-04 Replay of a v2 handshake | Single-use server nonce (replayed nonce → `auth_failed`), timestamp skew check (300 s), signature over `<device_id>:<nonce>:<server fingerprint>`. |
| T-05 Device-key theft | Private key never leaves the phone secure storage; server stores only the public key; revoking the device removes the key binding. |
| T-06 Server identity change | App compares `hello_ok.fingerprint` with its pin and closes **4426**, requiring re-pair. |
| T-07 Downgrade to legacy token / v1 | A record with a public key rejects legacy-token auth (4403); a v2 client requires `v=2` + `device_key` in the challenge and never falls back; v1 fallback exists only for legacy records without a key on LAN. |

### 4.2 Authorization and policy

| Threat | Mitigation |
|---|---|
| Over-privileged device | Per-device least-privilege permissions (`input.pointer`, `input.keyboard`, `input.media`, `screen.view`, `files.upload`); `input.system` off unless granted and the server `system` cap is enabled. |
| Live permission downgrade not applied | Permission changes push `permissions`; the next forbidden message gets `error: forbidden`; affected stream/upload stops and held input is released. |
| Concurrent controllers / stuck input | Optional single-controller gate (`single_controller`); held buttons/keys released on disconnect, revoke, pause/panic, screen stop and error. |
| Server misuse | Panic hotkey disconnects all clients, releases input, pauses server (WS + `/pair` refuse) until tray Resume; tray indicator shows connected device. |

### 4.3 Transport and network boundary

| Threat | Mitigation |
|---|---|
| Internet or foreign peer reaches the listener | Source-address filter (private/loopback ranges only) before HTTP/WS handling; bind address validated to private/loopback/unspecified; refuse start with no private interface; no relay/NAT traversal/outbound calls. |
| Frame abuse / memory exhaustion | 64 KiB text frame cap, 65,536 B legacy chunk cap (256 KiB credit mode), 512 KiB JPEG cap, 1 MiB transport guard, per-bucket rate limits, 5 s handshake and 15 s idle timeouts. |
| Unauthenticated data leak | Server sends nothing before authentication; unauthenticated socket closes 4401 after 5 s. |

### 4.4 Input, screen and files

| Threat | Mitigation |
|---|---|
| Arbitrary key injection | Key allowlist (`bad_key`); `text` ≤ 256 chars; `hotkey` 2–4 keys; rate limits. |
| Path traversal / overwrite / device names | Sanitizer in `SECURITY.md` §8; save only inside `Received/`; collision suffixes; never overwrite; reserved Windows names rejected. |
| Executable / script upload | Blocked extensions `.exe .bat .cmd .ps1 .msi .scr .vbs .js .hta .lnk .jar .reg .com` unless `allow_executables = true`; files never auto-opened; not antivirus scanning. |
| Corrupt or forged upload | SHA-256 verified at `file_end`; mismatch → `checksum_mismatch` and partial file deleted; size/concurrency/quota/disk-floor checks; abandoned uploads expired and deleted. |
| Screen or input without consent | Every session is authenticated; v2 sessions check permissions; lock/UAC/sign-in screens are only controlled when the optional zero-network `PocketDeskHelper` service is explicitly installed (see `docs/adr/0009-secure-desktop-helper.md`). |
| Local IPC privilege escalation | Named pipe `\\.\pipe\PocketDeskHelper` uses `PIPE_REJECT_REMOTE_CLIENTS`, `FILE_FLAG_FIRST_PIPE_INSTANCE`, `max_instances = 1`, DACL restricted to `SYSTEM`, `Administrators`, and the active console user SID, client-side `S-1-5-18` server verification, same-session client PID verification, 1 MiB cap, strict Pydantic/key allowlist, `Default`-desktop refusal, no shell/file/clipboard ops, and `release_all` on disconnect. Residual risk: until `PocketDeskNet` virtual-account split (`ADR-0010`) and per-process/per-device authorization land, a compromised process running as the same console user can connect while the helper is active. |
| Clipboard exfiltration or injection | Manual by default; opt-in auto sync runs only while the app is in the foreground, skips sensitive/excluded clipboard items on both manual `clipboard_get` and automatic `clipboard_watch` (atomic single-`OpenClipboard` check on Windows, `EXTRA_IS_SENSITIVE` on Android), uses in-memory SHA-256 echo prevention, and stops immediately when backgrounded or revoked; requires `clipboard` cap and `clipboard.text` permission; rate-limited (10 msg/s); size-capped (16,384 chars / 49,152 UTF-8 B); lone surrogates/control chars rejected; contents never stored, logged, or echoed in errors. |
| Malicious Android share intent | Only `content://` stream URIs are accepted (no `file://`); basename sanitized; size checked against 2 GiB cap; copied to private cache and deleted after upload/dismiss; existing server sanitizer/extension blocklist/SHA-256 checks still apply. |

### 4.5 Endpoint and local threats

| Threat | Mitigation |
|---|---|
| Secret leakage | Tokens, pairing codes, private keys and typed text are never logged; audit log filters secrets; `tokens.json`/`devices.json`/keys/cert use owner-only ACLs (`System32\icacls.exe` on Windows); QR PNG in temp deleted after the code expires or server pauses. |
| Unauthenticated "local admin" access | Admin actions are only in the in-process tray; there is no admin HTTP/WS endpoint. |
| Clock/timing abuse | Injectable clock in tests; TTL/lockout enforced on the server; ping RTT is informational only. |

## 5. Residual risks and accepted limits

- The self-signed certificate and unsigned EXE/installer trigger OS warnings;
  pinning is the trust anchor for the app.
- DHCP IP change regenerates the certificate on next start and requires
  re-pairing; live rotation is not implemented.
- `PocketDeskHelper` is merged in `v0.1.2` as an opt-in helper script, but is
  **not yet bundled into the Inno Setup installer** and still shares the
  console-user SID boundary (rather than the planned `PocketDeskNet` virtual
  service account) and blocking synchronous pipe I/O. It has **not** been
  verified on real Windows 10/11 hardware.
- TLS and Windows input behaviour are verified with fakes on Linux and CI
  Windows builds; a clean Windows 10/11 machine and a physical Android phone
  remain manual release checks (`RELEASE-CHECKLIST.md`).
- The blocked-extension list is a denylist, not malware scanning.
- No antivirus integration; `pip-audit` runs in CI with the documented Pillow
  advisory ignored (not reachable in PocketDesk).
- No Python lockfile is committed yet, and there is no automated vulnerability
  scan for Flutter packages (`mobile/pubspec.lock` pins versions).
- No hardware-backed keystore guarantee is enforced for the device key.
- File transfer has no resume; a dropped upload is discarded (partial deleted).
- Internet connectivity, NAT traversal, encrypted relay, and pre-sign-in
  unattended access are long-term product requirements not yet implemented.

## 6. Required security tests

| Area | Test / coverage |
|---|---|
| Auth gate, bad token, version mismatch, frame/close codes | `test_ws.py`, `test_protocol.py`, `test_protocol_golden.py`, `test_security_fixes.py` |
| Pairing code burn, TTL, lockout, layered rate limits | `test_auth.py`, `test_pairing_rate_limits.py`, `test_r7_pairing.py` |
| v2 handshake: bad signature, replay, revoked key, legacy least privilege, no downgrade, resume, idle activity | `test_v2_handshake.py` |
| Permissions denial and live changes | `test_r7_policy.py` |
| File sanitizer, blocked extensions, checksum, traversal, size | `test_files.py`, `test_security_fixes.py` |
| Input allowlist, Unicode, SendInput regression (QA-001) | `test_input.py` |
| Foreign IP refusal, private bind validation | `test_network.py`, `test_config.py` |
| Panic, revoke, tray/audit/no-secret log hygiene | `test_r7_devices_ui.py`, `test_ws.py`, `test_security_fixes.py` |
| Mobile: pinning, QR payload, pairing fallback (QA-012) | `mobile/test/pinning_test.dart`, `qr_payload_test.dart`, `pairing_approval_flow_test.dart` |
| Parser mutation fuzz | `test_parser_fuzz.py` |

## 7. Review triggers

Re-run this checklist when: a pairing or handshake message changes, a new
message/feature is added, a dependency is added or upgraded, a new OS is
supported, a release is tagged, or any security finding is opened.
