# Testing Strategy

## Layers
| Layer | Tool | What |
|---|---|---|
| Unit | pytest | pydantic message validation, key allowlist, filename sanitizer, blocked extensions, token hashing, rate limiter/buckets, binary frame codec, config defaults |
| Integration | pytest-asyncio + a real WSS client against the in-process `aiohttp` server | handshake (v1 and v2), auth failures, ping/RTT, input routing with **fake injectors**, pairing HTTP flow with fake clock |
| Security | pytest | the 18 tests in `SECURITY.md` §12, tagged and run in their respective milestones |
| Manual | checklist below | real phones/PCs |
| Mobile | `flutter_test` + `flutter analyze` | protocol framing, pinning rejection, QR parsing, pairing fallback, settings; Android debug APK builds |

## Automated CI and release workflows

`.github/workflows/ci.yml` runs:

- `server` (Linux): `ruff check`, `ruff format --check`, `mypy src`, full
  `pytest`, and `pip-audit` with the documented Pillow ignore.
- `server-windows` (Windows): full `pytest -q`.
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
- `server/tests/conftest.py` mocks private LAN interface discovery (`192.168.1.10`) for every test, so the suite also passes on CI/hosts with no private adapter; the refusal tests override it to `()` explicitly.
- Coverage target **≥ 80 %** on `auth/`, `protocol/`, `transport/`, and `files/` (sanitizer and hashing paths).
- Every protocol change requires updating `PROTOCOL.md` / `PROTOCOL-V2.md` first and adding a matching test in the same commit.
- Tests never weaken a security assertion to pass; tests are removed only when their feature is removed.

## Dependency audit
CI runs `pip-audit` in the `server` job. It ignores `CVE-2026-137940`
(Pillow 13.0.0 ImageMath integer overflow) because Pillow 13.0.0 is the latest
release and no fixed release exists yet. PocketDesk does not call
`PIL.ImageMath`. This ignore needs the owner's recorded risk decision in
`THREAT-MODEL.md` §5; remove it in `.github/workflows/ci.yml` when a fixed
Pillow release is on PyPI and update the pinned version. Flutter packages are
locked in `mobile/pubspec.lock` but not scanned by an automated vulnerability
tool yet.

## Latency measurement
Client sends `ping` with `n` = epoch ms; RTT = `now_ms - n` displayed in the UI. Record typical values (idle, streaming) in `docs/PERF.md`. Targets: RTT < 20 ms idle on 5 GHz Wi-Fi; input-to-cursor < 50 ms; screen view ≥ 10 fps at 1080p; PC CPU < 25 % at defaults.

## QA regression coverage

| Bug | Regression test(s) | Status |
|---|---|---|
| QA-001 — input injection stops after typing text | `server/tests/test_input.py::test_send_units_uses_private_windll_and_restores_prototype` | Automated passes; physical Windows typing-then-click retest remains manual. |
| QA-011 — LAN QR code rejected by v2 `pair_request` | `server/tests/test_r7_pairing.py::test_lan_qr_code_is_accepted_by_pair_request_once`, `test_lan_qr_code_pairs_v2_once_and_reconnects` | Automated passes; physical phone QR scan remains manual. |
| QA-012 — v1/v2 pairing fallback fragile | `mobile/test/pairing_approval_flow_test.dart` (`pairWithFallback` matrix: QR v2 upgrade, QR v1 token, QR wrong code no v2 retry, manual v2 success, manual fallback on incompatible codes, manual wrong code/timeout no `/pair` retry, `noChallenge`); `server/tests/test_r7_pairing.py::test_legacy_pair_with_public_key_upgrades_to_v2_session` | Automated passes; physical phone pairing remains manual. |

## Manual test checklist (before each release)

Log every failure in [`QA-BUG-TRACKER.md`](QA-BUG-TRACKER.md) with a `QA-NNN`
id, build/commit, device and repro steps; update the status as fixes land.
The v1 LAN baseline is also in [`V1-REGRESSION.md`](V1-REGRESSION.md).

**Automated-emulator/host checks (run locally):**
- [ ] `server` checks: `ruff check .`, `ruff format --check .`, `mypy src`, `pytest`
- [ ] `mobile`: `flutter analyze`, `flutter test`
- [ ] No browser client files remain under `server/web/`; `GET /` returns the app-required notice and asset paths return 404
- [ ] `flutter build apk --debug`
- [ ] `packaging/build_windows.ps1` builds `dist\PocketDesk.exe` and the Inno Setup installer; packaged smoke covers bundled TLS, auth gate and native status window
- [ ] Logs contain no token, code, private key, or typed text

**Windows 10 and Windows 11 clean-machine install/uninstall**
Use a clean VM or spare PC for each OS, with no Python installed and no prior
PocketDesk data. Repeat on Windows 10 x64 and Windows 11 x64.

1. Confirm no `PocketDesk` service, firewall rule or startup shortcut exists.
2. Run `PocketDesk-<version>-Setup.exe`; accept UAC; choose desktop and
   Start-with-Windows.
3. Confirm `Program Files\PocketDesk` has the EXE and uninstaller; confirm one
   Start-menu, desktop and Startup shortcut.
4. Confirm exactly one firewall rule `PocketDesk Server (installed)` is inbound,
   TCP 8765, profile **Private**, program is the installed EXE.
5. Start PocketDesk; confirm the tray icon appears, the log file exists under
   `%APPDATA%\PocketDesk`, and `https://127.0.0.1:8765/` responds over TLS.
   Confirm no Windows service was installed and no LocalSystem/agent process
   exists.
6. Reboot with Start with Windows and confirm the tray returns.
7. Run the installer again (upgrade/reinstall); confirm one firewall rule, one
   startup entry, and data preserved.
8. Uninstall; confirm program files, shortcuts, startup entry and firewall rule
   are gone. Confirm `%APPDATA%\PocketDesk` and `%USERPROFILE%\PocketDesk\Received`
   remain.
9. Repeat the install as a normal (non-admin) user; confirm PocketDesk runs in
   the tray without a service.
10. Also test the portable EXE firewall prompt: allow **Private** only.

**Android phone + Windows PC**
Record every step as pass/fail with evidence. Use a non-guest 5 GHz Wi-Fi.

1. **Fresh installation:** install the signed release APK on a clean phone;
   open it and confirm no crash and no stored pairing.
2. **QR scanning:** tray **Show pairing QR**, scan camera QR; confirm pairing
   completes in under 3 seconds.
3. **Manual pairing fallback:** hide/deny camera; enter address, port, code and
   full 64-character fingerprint; confirm pairing (check `Show pairing code`
   works for the manual flow).
4. **Certificate pinning:** restart server after changing certificate (or use a
   second PC); confirm app rejects the old pin and requires re-pairing.
5. **Touchpad movement:** drag one finger; confirm cursor follows smoothly.
6. **Click and drag:** tap, double-tap, hold-drag, left/middle/right buttons;
   confirm no stuck button after lift.
7. **Keyboard and Unicode:** type `Hello, World! ñ 😀` in Notepad; confirm
   backspace, Enter, arrows, sticky Ctrl+C and Win+D. Then click/scroll/
   backspace again (QA-001 regression).
8. **Media shortcuts:** play/pause, next, prev, volume, mute in Spotify/YouTube;
   presentation buttons in PowerPoint or Google Slides.
9. **Screen streaming:** start screen view; confirm JPEG frames, stats, presets
   Smooth/Balanced/Sharp/Custom, cursor visible.
10. **Screen drag and scroll:** Control mode drag a window; two-finger scroll;
    long-press right click; two-finger tap right click; View mode sends no
    input.
11. **Precision loupe:** enable loupe; tap a small target at 2× and 4× zoom;
    confirm taps land at the crosshair within 5 px; haptic on press.
12. **Orientation changes:** rotate during streaming; landscape fullscreen
    locks and restores; toolbar hides/reveals.
13. **Background and foreground:** background the app while streaming; confirm
    stream pauses and wake lock releases; return; confirm auto-resume.
14. **Reconnection:** disable Wi-Fi 10 s and restore; confirm reconnect without
    re-pairing; confirm screen auto-resumes only if it was active; manual Stop
    stays stopped.
15. **File upload:** upload a small file and a large file; confirm progress,
    SHA-256 success, saved to `%USERPROFILE%\PocketDesk\Received\`; try a
    hostile filename and `payload.exe`; try `test.vbs`, `test.js`, `test.hta`,
    `test.lnk`, `test.jar`, `test.reg`, `test.com` and confirm `forbidden`.
16. **Revocation:** revoke the phone from the tray; confirm live socket closes
    and reconnect fails.
17. **Panic:** press `Ctrl+Alt+Shift+P`; confirm all clients disconnect and the
    server pauses until tray Resume.
18. **Windows reboot:** with Start with Windows, reboot; confirm tray and
    pairing survive; retest touchpad and screen.
19. **Uninstall and data preservation:** uninstall; confirm data stays, then
    reinstall and confirm pairing/settings are usable.

**Network testing**

| Network case | Expected | Result / evidence |
|---|---|---|
| Same 5 GHz Wi-Fi | Pair, control, screen ≥ 10 fps, upload work | Not run |
| Wi-Fi disconnect/reconnect | Reconnect within 10 s, no re-pair, auto-resume active stream | Not run |
| DHCP address change | Old pin rejected after new certificate/QR; re-pair works | Not run |
| Guest Wi-Fi / client isolation | Connection fails or is blocked; server accepts private LAN only | Not run |
| Different networks | Not supported in v1 (no relay) | Not applicable |

## Soak test

`server/tests/test_soak.py` is an opt-in stream soak. It skips in normal test
runs unless `POCKETDESK_SOAK_SECONDS` is set:

```bash
cd server && POCKETDESK_SOAK_SECONDS=1800 .venv/bin/python -m pytest tests/test_soak.py -s -q
```

It mixes pointer, key, tap and ping messages into a 15 fps changing screen
stream and fails on server ERROR logs, stuck input, a stalled stream or RSS
growth above 10% after warm-up.

## Failure-case coverage index
The security cases are enumerated in `SECURITY.md` §12 items 1–18 (with milestone tags): no-hello timeout, bad token, version mismatch, lockout, path traversal, bad key, oversized text frame, unknown binary type, oversized chunk → 4409, checksum mismatch, executable rejection, system gating, foreign IP, fingerprint mismatch, rate limits, panic, revocation, log hygiene.
