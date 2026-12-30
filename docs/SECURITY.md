# Security Requirements

PocketDesk can type, click, and read the screen of a PC. Treat it as remote-access software. **Every item here is mandatory and must be verified before its milestone is ticked.**

> These are the v1 LAN requirements. The LAN threat model is in
> [`THREAT-MODEL.md`](THREAT-MODEL.md). Internet relay, unattended access and
> the browser client are not part of v1.

## Threat model
| Threat | Mitigation |
|---|---|
| Someone on the same Wi‑Fi connects | Pairing required; unauthenticated sockets receive nothing and are closed in 5 s (§4). |
| Sniffing / MITM on LAN | TLS everywhere; Flutter pins the certificate fingerprint and the v2 server identity fingerprint from the QR (§3). |
| Brute-forcing the pairing code | 6-digit one-time code, 120 s expiry, 5 tries/code, 5-min IP lockout, global limit (§1). |
| Stolen phone | Device/key revoked per device and via "Revoke all" in the tray (§5). |
| Malicious message (traversal, huge payload, bad key) | Strict pydantic validation, 64 KiB text-frame cap, 65,536 B chunk cap, key allowlist, filename sanitizer, blocked extensions (§7, §8). |
| Internet exposure | Bind on all interfaces but accept only private-range sources (filter before HTTP/WS); refuse to start with no private interface; no relay or NAT traversal (§6). |
| Accidental control / runaway input | Tray indicator, panic hotkey, input release on disconnect (§5, §9). |
| Supply chain | Pinned versions, `pip-audit` in CI, no telemetry (§10, §11). |

## 1. Pairing
- PC shows a QR and a **6-digit code** in the tray window and/or console.
- QR payload: `https://<ip>:<port>/?code=<6-digit>&fp=<sha256-hex>` (see `PROTOCOL.md` §2).
- `POST /pair` consumes a code **once**, within **120 s**. On the LAN the v2
  `pair_request` consumes the same QR code once under the same rules.
- Wrong/expired/used code → `401 auth_failed`; 5 failures burn the code; 5 failures per IP in 5 min → 5-min IP lockout; global limit 20/min.
- Token = `secrets.token_urlsafe(32)` (256-bit entropy, 43 chars) for legacy v1
  records. Server persists **only** `sha256(token)` (lowercase hex) with device
  name, created and last-seen time. Plaintext tokens and pairing codes are never
  persisted or logged. The tray's QR PNG is written to the OS temp directory only
  while the code is valid and is deleted when the code expires or the server stops.
- v2 pairing binds the phone's Ed25519 device public key to a device record; the
  private key stays on the phone. No reusable bearer token is issued for a
  key-paired device.
- Re-pairing creates a new device record; "Revoke" deletes it (`devices.json` /
  token hash). Revoked devices fail `hello`/`hello_v2` immediately.

## 2. Credential storage
- Server: device records and legacy token hashes in the config dir, file mode
  `0600` (Windows: ACL restricted to the current user via `System32\icacls.exe`);
  `server_identity.key` and TLS key are owner-only.
- Flutter client: device private key, endpoint and pins in
  `flutter_secure_storage` (Keychain / Keystore). Never in plain `SharedPreferences`.

## 3. TLS and fingerprint
- Self-signed cert generated on first run: **EC P‑256** preferred (RSA 2048 acceptable), 10-year validity.
- Stored in the user config dir with `0600` permissions (Windows: current-user ACL).
- SAN must include **every private IP** the server advertises plus the machine hostname. If the detected private-IP set changes (e.g., DHCP), regenerate the cert, re-print the QR, and invalidate old pins; the user re-pairs.
- Fingerprint = lowercase SHA‑256 hex (64 chars) of the DER cert; included in the QR.
- **Flutter:** programmatically verify the presented cert fingerprint against the pinned value; reject any mismatch before sending `hello`/`hello_v2`. On v2 also compare `hello_ok.fingerprint` with the pinned server identity fingerprint and close **4426** on a mismatch.
- **No browser client:** the app is the only client, so there is no manual
  fingerprint-check flow.

## 4. Auth gate
- First WS message must be a valid `hello` (v1) or the v2 `challenge`/
  `hello_v2` exchange within **5 s**; nothing else is processed or sent before then.
  `hello_v2.nonce` must match the server-issued `challenge.nonce` for that socket.
- Auth failure → `error: auth_failed`, close **4401**. No handshake → close 4401 after 5 s.
- Protocol-version mismatch → `error: unsupported`, close **4402**.
- A legacy token (v1 `hello` or v2 `hello_v2` with `token`) for a device that has a device key → `error: forbidden`, close **4403**.
- No message of any kind within 15 s on an authenticated socket (v1) or 900 s (v2) → close **4000**.

## 5. Device trust, indicators, revocation
- Multiple devices may connect; every connected client may send input unless the
  optional single-controller mode is enabled. The tray lists them all with
  **Disconnect** and **Revoke** actions; "Revoke all" is always available.
- First connection from a newly paired device shows a **non-blocking** PC
  notification naming the device. Disconnect and Revoke are in the tray
  **Devices** menu; the notification does not gate the connection, so
  auto-reconnect still holds.
- Tray indicator states:
  | State | Colour | Label |
  |---|---|---|
  | Idle, no clients | grey | `PocketDesk running (no device)` |
  | Paired, no live client | green | `Waiting for device` |
  | Client connected | orange | `Controlled by <most recently active device>` (` (+N)` if more connected) |
  | Presenting | orange | `Presenting: <device>` (` (+N)` if more connected) |
  | Screen streaming | blue | `Screen shared with <device>` (` (+N)` if more connected) |
  | Paused | grey | `PocketDesk paused` |
- Revocation takes effect immediately: live sockets are closed and permission lookup fails closed (`frozenset()`) when the device record is absent.

## 6. Bind address and network boundary
- Default bind `0.0.0.0` **with source filtering**. Allowed source ranges:
  - IPv4: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16`
  - IPv6: `fc00::/7`, `fe80::/10`
  - Loopback `127.0.0.0/8` and `::1` are allowed for local tests.
- Connections from any other source → refused before HTTP/WS handling and logged as `refused_foreign_ip` (IP only, no other payload).
- Pairing is refused if no private interface is available. Never bind to a public IP.
- No telemetry, STUN/TURN, background auto-update phone-home, relay or other outbound calls. LAN/mDNS is the only runtime path. The only outbound HTTPS exception is an **explicit user-initiated** "Check for updates" request to GitHub Releases (`Abhishek-karma/PocketDesk`) with host allowlisting and mandatory `SHA256SUMS.txt` verification before launching any downloaded file.

## 7. Input safety
- Key allowlist only (`PROTOCOL.md` §4.2); anything else → `bad_key`. `text` ≤ 256 characters; `hotkey` 2–4 keys.
- `system` actions (`lock`, `sleep`) are **off by default**; only present in `caps` when `allow_system_actions = true` on the PC.
- System audio streaming is opt-in per device (`audio.listen`, not auto-granted to existing/legacy records), off by default, captures only Windows WASAPI render-loopback (never a microphone), uses bounded drop-old buffers (≤ 3 server frames ≈ 60 ms), and stops on stop, disconnect, revoke, permission removal, pause and panic. Audio is never written to disk or logged.
- Rate limits per connection: pointer 200/s, text (`text`, `key`, `key_batch`) 20/s, hotkey 10/s, clipboard (`clipboard_set`, `clipboard_get`, `clipboard_watch`) 10/s, screen 60/s, other 20/s (`PROTOCOL.md` §8). File chunks are bounded by frame size and concurrent-transfer limits. Release messages (`up`, key/pointer `a:"up"`) and `audio_stop` bypass rate limits.
- Clipboard text is manual by default with optional opt-in auto sync **only while the phone app is in the foreground**. Both manual `clipboard_get` and automatic `clipboard_watch` skip sensitive/excluded items (using a single atomic `OpenClipboard()`/`CloseClipboard()` check on Windows and `EXTRA_IS_SENSITIVE` on Android), use in-memory SHA-256 echo suppression, are capped at 16,384 characters and 49,152 UTF-8 bytes, reject lone surrogates and control characters other than `\r`, `\n`, `\t`, require the `clipboard` cap and `clipboard.text` permission on v2 sessions, and are never stored on disk, logged, or echoed in errors.
- Move deltas are coalesced at ~8 ms; any held mouse buttons are released on disconnect, panic, or error.
- Never log typed text, clipboard contents, tokens, or pairing codes. Log device names, connect/disconnect, error codes, and source IPs.

## 7a. Optional secure-desktop helper IPC (Windows)
- `PocketDeskHelper` (`LocalSystem`) has **zero network sockets**, **zero TLS/pairing keys**, **zero file-transfer code**, **zero shell execution**, and **zero clipboard access**.
- Named pipe `\\.\pipe\PocketDeskHelper`: `PIPE_REJECT_REMOTE_CLIENTS`, `FILE_FLAG_FIRST_PIPE_INSTANCE`, `max_instances = 1`, DACL restricted to `SYSTEM` (`S-1-5-18`), `Administrators` (`S-1-5-32-544`), and the active console user SID; client verifies server PID is `S-1-5-18` with `SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION`; server verifies client PID belongs to the active console session.
- Framing: 4-byte big-endian length prefix, 1 MiB hard cap, strict Pydantic schema (rejecting `NaN`/`Infinity` and lone surrogates) and `ALLOWED_KEYS` allowlist on every request.
- Worker spawns with `TOKEN_SESSION_ID` + `TokenUIAccess = 1`, refuses capture/input on `Default` desktop (`DesktopKind.ACTIVE`), and isolates capture (`mss`) and input (`SendInput`) onto separate clean `0x01FF`-attached threads (`docs/adr/0009-secure-desktop-helper.md`, `docs/adr/0010-audit-remediation-and-architecture.md`).
- Pipe disconnect, error, or return to `Default` immediately releases all held mouse buttons and modifier keys. Never log typed text, keys, or screen frames.
- **Status note:** `PocketDeskHelper` is merged on `main` (`v0.1.2`) as an opt-in helper script but is **not yet bundled into the Inno Setup installer or verified on real Windows 10/11 hardware**. See [`RELEASE-CHECKLIST.md`](RELEASE-CHECKLIST.md) and [`adr/0010-audit-remediation-and-architecture.md`](adr/0010-audit-remediation-and-architecture.md).

## 8. File safety
- Save only inside `~/PocketDesk/Received/`. Resolve the final path and verify it is still inside that directory before every write.
- Sanitize algorithm, in order:
  1. Reject `name` with control, bidi, or format characters.
  2. Take the basename after the last `/` **and** the last `\`.
  3. Remove any `..` segments; replace remaining path separators with `_`.
  4. Replace Windows-invalid characters (`< > : " | ? *`) with `_`, trim leading/trailing dots and spaces, and collapse runs of `_`.
  5. Reject Windows reserved names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, case-insensitive, with or without extension).
  6. Truncate to 255 bytes of UTF‑8 without splitting a code point; append a short hash if truncation occurred.
  7. If the target exists, append ` (1)`, ` (2)`, … before the extension. Never overwrite.
- Reject executable extensions `.exe .bat .cmd .ps1 .msi .scr .vbs .js .hta .lnk .jar .reg .com` unless `allow_executables = true` on the PC → `forbidden`.
- Size limit `max_file_size_bytes` default 2 GiB, checked at `file_begin` → `too_large`. Max 2 concurrent transfers across the PC. R10 adds per-device and total storage quotas plus a free-disk floor; declared sizes are reserved until completion, and quota failures return `too_large` before a partial file is created.
- SHA‑256 verify at `file_end`; mismatch → `checksum_mismatch` and delete the partial file. Disconnect mid-transfer also deletes only that connection's partial files.
- Optional credit mode caps queued bytes at 256 KiB and allows credit chunks up to 256 KiB. A chunk above the granted allowance gets `forbidden` without being written; later windows require `file_credit_request`. Legacy chunks keep the 65,536-byte limit.
- Notify the PC on successful completion with the sanitized name and size.

## 9. Panic and failure handling
- Global PC hotkey **`Ctrl+Alt+Shift+P`**, configurable via `panic_hotkey`. Instantly disconnects all clients, releases any held input, and **pauses** the server: the WS endpoint stops accepting new connections; HTTP `/pair` is disabled. Resume only from the tray ("Resume server") or a restart. Show a clear tray message while paused.
- Any socket error or close releases any buttons held by that connection.
- Rate-limit abuse (3 violations in 10 s) closes that socket with **4413**; the PC and other clients are unaffected.

## 10. Dependencies
- Pin all dependency versions in `server/pyproject.toml` (upper and lower bounds where practical), commit the lockfile, and run `pip-audit` in CI. Never add a paid dependency without asking the human.

## 11. Telemetry
- None. No analytics, crash phone-home, or background update checks. The only outbound traffic during normal operation is LAN responses to paired clients (plus normal mDNS/SD). A user may explicitly click **Check for updates** in Settings to fetch release metadata (and, if confirmed on Windows, the installer + `SHA256SUMS.txt` over HTTPS with strict host allowlisting and SHA-256 verification) from `Abhishek-karma/PocketDesk` on GitHub.

## 11a. Release signing and dependency audit

- Android release builds require an externally supplied keystore through
  `POCKETDESK_KEYSTORE_PATH`, `POCKETDESK_KEYSTORE_PASSWORD`,
  `POCKETDESK_KEY_ALIAS` and `POCKETDESK_KEY_PASSWORD`. The release build fails
  when they are missing and never falls back to debug signing. No keystore,
  password or certificate is committed. CI uses a temporary keystore only to
  verify the signing configuration; the tag release workflow uses GitHub
  secrets and verifies the APK certificate SHA-256 against the keystore before
  publishing.
- `pip-audit` runs in CI. The only current ignore is `CVE-2026-137940`
  (Pillow 13.0.0 `ImageMath`, no fixed release and not used by PocketDesk).
  Removing the ignore is required when a fixed Pillow release exists. New
  ignores need a written reason and the owner's risk decision.
- There is no automated vulnerability scan for Flutter packages yet; versions
  are pinned in `mobile/pubspec.lock` and the gap is recorded in
  `THREAT-MODEL.md` §9.2.

## 12. Security tests
Automated, using fake injectors and an injectable clock. Each test is tagged with the milestone that implements the feature; **run and pass it in that milestone's commit**:

1. **(M1)** Connect without `hello` → closed within 5 s (fake clock), no frames received.
2. **(M1)** Valid `hello` with wrong token → `auth_failed`, close 4401.
3. **(M1)** `v: 2` in `hello` → `unsupported`, close 4402.
4. **(M1)** Five wrong pairing codes burn the code and lock the IP; the sixth attempt → 429 `rate_limited`.
5. **(M5)** `file_begin` with name `../../x.txt` → sanitized to `x.txt` inside Received; also test `..\..\x.txt`, `C:\x.txt`, `CON.txt`, and a 300-character name.
6. **(M2)** `key` with `k:"powershell"` → `bad_key`.
7. **(M1)** Text JSON frame > 64 KiB → close 4409.
8. **(M1)** Binary frame with unknown type byte → `bad_message`, socket stays open.
9. **(M5)** File chunk > 65,536 B → close 4409, partial transfer deleted.
10. **(M5)** `file_end` with wrong `sha256` → `checksum_mismatch`, partial file deleted.
11. **(M5)** Executable name `payload.exe` with default settings → `forbidden`.
12. **(M4)** `system` action with `allow_system_actions = false` → `forbidden`; with true → dispatched to a fake.
13. **(M1)** Request from a public source IP → refused before handling.
14. **(M6)** TLS fingerprint mismatch (fake cert) → Flutter client rejects before `hello`; v2 server identity mismatch closes 4426.
15. **(M2/M3)** Rate limits: pointer/text/hotkey (M2) and screen (M3) exceed → `rate_limited`, then close 4413 after repeated abuse.
16. **(M4)** Panic hotkey → all fake connections closed, held-button fake reports released, WS refuses new connections until resumed.
17. **(M1 backend, M4 UI)** Revoked device → `auth_failed` on next connect; live socket closed on revoke.
18. **(M1/M2)** No secret leakage in logs: grep captured logs for the test token and code (M1), and typed text (M2) → zero matches.
