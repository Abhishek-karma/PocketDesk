# ADR-0010: Audit Remediation & Security Hardening Decisions

- **Status:** Accepted (implemented incrementally on `main`; Windows runtime items tracked separately)
- **Date:** 2026-12-28

## Context

The December 2026 principal-architect audit across server, Windows helper,
packaging, CI, and Android/Flutter identified concrete security and reliability
gaps against the existing ADRs and security docs — including:

1. `hello_v2` did not bind the client-submitted nonce to the server-issued
   challenge nonce (`ws_server_handle.py`, `ws_server_auth.py`).
2. `_session_permissions()` fell back to cached `session.permissions` when a
   device record was deleted during revocation (`ws_server_dispatch.py`).
3. Key-paired devices created via `POST /pair` retained a `token_hash`, allowing
   downgrade to v1 `hello` and bypassing v2 `input.system` permission gating.
4. `PocketDeskHelper` lacked `FILE_FLAG_FIRST_PIPE_INSTANCE`, client-side
   `S-1-5-18` server-SID verification, `Default`-desktop refusal, capture size
   fallback to `too_large`, and explicit `release_all()` wiring on disconnect,
   revoke, and panic.
5. `WindowsClipboard` checked sensitivity outside the `OpenClipboard()` lock on
   auto-sync and skipped it entirely on manual `clipboard_get`.
6. `server_identity.key` used POSIX `os.chmod(0o600)` instead of Windows ACLs
   (`restrict_file()`), and `fs_security.py` relied on env vars and bare
   `icacls`.
7. Android `DeskClient` lacked strict `serverFingerprint` / `methods` checks on
   `hello_ok`/`challenge`, full probe timeout, pong liveness checks, and
   `android:allowBackup="false"`. `MediaScreen` lacked `connected` propagation.

## Decisions

1. **Bind `hello_v2.nonce` to per-connection `session.challenge_nonce`:**
   compare with `secrets.compare_digest`, clear immediately after use, and bound
   in-memory nonce/drop caches.
2. **Fail closed on revocation and pause:**
   `_session_permissions()` returns `frozenset()` when the device record is
   missing. Re-check device existence before sending `HelloOk`. Check
   `self.paused` at the top of `_pair_request()`, `_hello()`, and `_hello_v2()`
   and clear pairing codes/QR image on `pause()`.
3. **Prevent v1 downgrade for key-paired devices:**
   Validate `public_key` before consuming the `/pair` code. Do not accept v1
   `hello` bearer-token authentication for any record that has a `public_key`.
4. **Harden `PocketDeskHelper` without breaking `Default`-desktop isolation:**
   - Add `FILE_FLAG_FIRST_PIPE_INSTANCE` on pipe creation and
     `SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION` + `S-1-5-18` server-PID
     verification on pipe open.
   - Refuse `Default`-desktop (`DesktopKind.ACTIVE`) capture/input inside the
     helper (allowing `PingReq` and `ReleaseAllReq` always) so no normal-user
     process can bypass UIPI on the unlocked desktop.
   - Include a mandatory label (`S:(ML;;NW;;;HI)`)? **Wait:** an unelevated
     normal-user tray process runs at Medium IL (`ME`), so use `S:(ML;;NW;;;ME)`
     or omit `HI` until the low-privilege `PocketDeskNet` service split lands;
     keep `SY`/`BA` + console-user SID DACL plus server-SID verification today.
   - Invoke `helper_client.release_all()` on disconnect, revoke, panic, and
     desktop transitions, and clear `_held_*` only after `SendInput` succeeds.
   - Verify `$Root` / `$Python` / `$LogDir` ownership & reparse points in
     `helper_install.ps1` and `helper_worker.py` before running as `LocalSystem`.
5. **Atomic clipboard sensitivity check:**
   Check exclusion formats and DWORD flags under the same `OpenClipboard()` /
   `CloseClipboard()` block as `GetClipboardData(CF_UNICODETEXT)` for both
   auto-sync and manual `clipboard_get`.
6. **Transport & pre-sign-in roadmap (not implemented in this pass):**
   Long-term requirements (internet connectivity, encrypted relay fallback,
   NAT traversal, unattended access, pre-sign-in control after reboot, and
   signed standalone `PocketDeskHelper.exe` bundled in Setup) require:
   - Moving the network listener into a low-privilege virtual service account
     (`NT SERVICE\PocketDeskNet`) with shared `%ProgramData%\PocketDesk\`
     storage (ACL-protected, owner-verified, migrated with SHA-256 verification).
   - Keeping `PocketDeskHelper` zero-network and enforcing per-device
     `desktop.secure` authorization from a SYSTEM/Admin-only file.
   - Adding a transport-independent E2E session layer (Noise/X25519 or pinned
     Ed25519-authenticated TLS tunnel) so direct LAN, NAT traversal, and relay
     share identical authentication and confidentiality without ever exposing
     plaintext or private keys to a relay.

## Consequences

- Existing v1 LAN clients (legacy bearer tokens without `public_key`) and v2
  key-paired Android clients remain wire-compatible.
- Key-paired devices can no longer silently downgrade to v1 bearer tokens.
- Pre-sign-in (reboot before logon), internet relay, and bundled signed helper
  service EXE remain cleanly scoped for subsequent milestones with zero
  architectural dead ends.
