# v1 regression checklist

Baseline regression run for the frozen LAN v1 path. Run it before R1 and after
every milestone in `docs/ROADMAP-REMOTE.md`. Do not change v1 behaviour to make
an item pass; log failures in [`QA-BUG-TRACKER.md`](QA-BUG-TRACKER.md).

Automated items run in CI (`.github/workflows/ci.yml`): server job on Linux,
`server-windows` job on Windows, and `mobile` job on Linux.

## Pairing (QR + manual)

- [ ] Android: scan the PC QR code and connect on LAN.
- [ ] Manual: enter PC address, pairing code and certificate fingerprint.
- [ ] Web client: open `/`, check the fingerprint, pair with the 6-digit code.
- [ ] Wrong code 5 times burns the code and locks the source; 7th request is
      rate limited; code expires after 120 s.
- Automated: `test_auth.py` (one-time use, expiry, lockout, global limit),
  `test_ws.py` (`test_pair_connect_ping`, `test_pair_http_validation_and_one_time`,
  `test_pair_lockout_http`), Flutter `qr_payload_test.dart`, `pinning_test.dart`.

## Handshake and caps

- [ ] `hello` with valid token returns `hello_ok` with server name, OS and caps.
- [ ] Bad token, version mismatch, missing hello timeout and foreign IP are
      refused with the documented close/HTTP errors.
- Automated: `test_ws.py` (`test_no_hello_is_closed`), `test_protocol.py`,
  `test_auth.py`, `test_network.py`.

## Ping and idle close

- [ ] `ping` gets `pong` with the same `n`; RTT shows in the app.
- [ ] 15 s with no traffic closes the socket with 4000.
- Automated: `test_ws.py` (`test_pair_connect_ping`), `test_protocol.py`.

## Touchpad and keyboard

- [ ] Touchpad move, tap, double-tap, drag, two-finger scroll, pinch; settings
      for speed and natural scrolling work.
- [ ] Keyboard text (ASCII and Unicode), single keys, hotkeys and sticky
      modifiers work; typed text never appears in logs.
- Automated: `test_input.py`, `test_media.py`, `test_protocol.py`,
  `test_rate_limit.py`; Flutter `touchpad_rail_test.dart`,
  `keyboard_screen_test.dart`.

## Screen streaming

- [ ] `screen_start` returns `screen_info`; frames arrive, `screen_ack` drives
      flow control; `screen_stop` ends the stream and releases input.
- [ ] Monitor switch, cursor overlay, idle cadence and frame-size cap work as
      before.
- Automated: `test_screen.py`, `test_cursor.py`, `test_idle.py`,
  `test_protocol.py`; Flutter `screen_screen_test.dart`.

## File upload and checksum

- [ ] Upload a file from the phone to `Received/`; SHA-256 is verified.
- [ ] Bad checksum deletes the partial file; hostile names are rejected;
      blocked extensions are rejected; oversized chunk closes with 4409.
- Automated: `test_files.py` (including `test_bad_checksum_deletes_partial`,
  `test_oversized_chunk_closes_and_cleans`), `test_security_fixes.py`.

## Revoke

- [ ] Revoke a paired phone in the tray; its live socket closes and future
      connects fail. "Revoke all" closes every pairing.
- Automated: `test_ws.py` (`test_revoke_closes_live_socket`), `test_auth.py`
  (`test_revoke_and_persistence`, `test_revoke_hash_and_atomic_save`),
  `test_media.py` (`test_tray_disconnect_and_revoke_actions`).

## Panic and pause

- [ ] Panic hotkey disconnects all clients and pauses `/ws` and `/pair`;
      Resume restores normal service.
- Automated: `test_media.py` (`test_panic_pauses_and_resumes`),
  `test_tray.py` (`test_panic_hotkey_format`), `test_security_fixes.py`.

## Close and error codes

- [ ] 4000 idle, 4401 auth, 4402 version, 4409 frame size and 4413 rate limit
      abuse match `docs/PROTOCOL.md` §8/§9.
- [ ] Unknown text type keeps the socket open with `unknown_type`; unknown
      binary type keeps it open with `bad_message`.
- Automated: close-code assertions in `test_ws.py`, `test_protocol.py`,
  `test_rate_limit.py`, `test_security_fixes.py`.

## Result log

Record the date, commit, platform and result for every run:

| Date | Commit | Platform / client | Result | Notes |
|---|---|---|---|---|
| 2026-12-21 | 6b89d17 + R0 working tree | Linux (Freebuff VM), automated only | Partial pass | `flutter analyze` clean; `flutter test` 20 passed; doc scan clean. Server pytest not run in this VM. |
| 2026-12-21 | b1c267f | Linux (Freebuff VM), automated only | Pass | `ruff check .` clean; `mypy src` clean (win32 target); server `pytest` 186 passed; `node --check` passed for all 7 web JS files; `flutter analyze` clean; `flutter test` 20 passed. CI run 50756399429: `server`, `server-windows` and `mobile` all succeeded. |
| 2026-12-21 | 3afc805 | Linux (Freebuff VM), automated only | Pass | R1 split. `ruff check .` clean; `mypy src` clean; server `pytest` 216 passed (existing 186 unchanged, 30 new protocol golden tests); `node --check` passed; `flutter analyze` clean; `flutter test` 20 passed. CI run 50765096511: `server`, `server-windows` and `mobile` all succeeded. |
| 2026-12-21 | b1c267f | Windows PC + Android device, manual checklist | **Waived for now** | No Windows PC or Android device is available in this VM. The user waived this manual run on 2026-12-21 so R1 can start. Items above stay unchecked and must run before release. |
