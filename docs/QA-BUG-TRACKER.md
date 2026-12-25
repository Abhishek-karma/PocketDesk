# QA Bug Tracker

Living log of QA findings for PocketDesk. Every failure found during manual,
device or packaging QA gets a `QA-NNN` entry here. GitHub Issues are not used
for this project; this file is the source of truth for bug status.

> Never paste pairing codes, device tokens, certificate fingerprints or typed
> text into this file. Redact them from screenshots and logs too.

## How to log a bug

1. Reproduce on the latest build and note the exact build/commit.
2. Add one row to the **Bug index** with the next free `QA-NNN` id.
3. Copy the **Bug detail template** below the index and fill every field.
   Attach or link a screenshot/screen recording; keep large captures out of
   the repo.
4. Keep the status current: `Open` → `In progress` → `Fixed` → `Verified`.
5. On verification, record the build/commit that was retested. A fix is only
   `Verified` when the original steps no longer reproduce and a quick
   regression check of the surrounding feature passes.
6. If a bug is deferred, say why and which milestone it moves to.

## Severity

| Severity | Definition | Examples |
|---|---|---|
| **Blocker** | Cannot use the product, security/privacy issue, data loss, crash loop, or stuck input. No workaround. | Cannot pair; mouse button stuck down; token or typed text in logs; app crashes on launch. |
| **Critical** | A core feature is broken or unreliable; workaround is painful. | Screen stream never starts; drag leaves a window moving; file upload corrupts every time. |
| **Major** | Feature works but is degraded or fails in a common case; workaround exists. | Scroll rail too fast; tap offset at 2× zoom; reconnect needs a manual retry. |
| **Minor** | Edge case, cosmetic issue, or low-impact annoyance. | Toolbar overlaps in landscape; haptic missing on one button. |
| **Trivial** | Typo, alignment, or polish. | Label typo; icon 1 px off. |

## Status

| Status | Meaning |
|---|---|
| `Open` | Reproduced, not being worked on yet. |
| `In progress` | A fix is being implemented. |
| `Fixed` | Fix is in a build; awaiting verification. |
| `Verified` | Retested on the recorded build; original steps pass. |
| `Deferred` | Postponed; target milestone recorded. |
| `Won't fix` | Accepted limitation or out of scope; reason recorded. |
| `Duplicate` | Same as an earlier id; link it. |

**Triage rules:** Blockers stop the release and are fixed immediately.
Critical bugs must be fixed before the milestone is marked done. Major bugs are
fixed or explicitly deferred with a target milestone. Minor/Trivial bugs are
batched into polish work. A fix is never `Verified` on the same build that
introduced it — retest on the build that contains the fix.

## Bug index

| ID | Date | Area | Severity | Status | Target | Build | Summary |
|---|---|---|---|---|---|---|---|
| QA-001 | 2026-12-18 | Touchpad | Critical | Fixed | M8 | `PocketDesk 0.1.0` EXE, 2026-12-18 10:16:04 | Input injection fails after typing text: clicks, backspace, scroll, zoom and keys stop working |
| QA-002 | 2026-12-18 | Screen | Major | Verified | M8 | `17563f3` source, Flutter widget test | Screen view stays active and sends rejected taps after reconnect or stream error |
| QA-003 | 2026-12-18 | Screen | Major | Verified | M8 | `17563f3` source, in-process WSS repro | Screen taps use another client's monitor geometry |
| QA-004 | 2026-12-18 | Keyboard | Major | Verified | M8 | `17563f3` source, Flutter widget test | Flutter keyboard desyncs after text is typed while disconnected |
| QA-005 | 2026-12-18 | Keyboard | Minor | Verified | M8 | `17563f3` source, Flutter widget test | Special keys and shortcuts overtake queued keyboard text |
| QA-006 | 2026-12-25 | Screen | Critical | Verified | M8 | `main` `7e97c51`, headless Chrome | Web screen view crashes on start/preset: missing stats toggle element |
| QA-007 | 2026-12-25 | Touchpad | Major | Verified | M8 | `main` `7e97c51`, headless Chrome | Web scroll-rail fling moves the page about 1000× too far |
| QA-008 | 2026-12-25 | Screen | Major | Verified | M8 | `main` `7e97c51`, headless Chrome | Web pinch zoom does not accumulate |
| QA-009 | 2026-12-25 | Screen | Major | Verified | M8 | `main` `7e97c51`, headless Chrome | Web background pause leaves stream running; stop ordering; late `screen_info` reactivates view |
| QA-010 | 2026-12-25 | Packaging | Blocker | Verified | M8 | `main` `7e97c51` packaged EXE | Windowed EXE aborts at startup printing Unicode QR on cp1252/null stdout |
| QA-011 | 2026-12-25 | Pairing | Critical | Fixed | M8 | `main` `7e97c51`, server tests | Flutter QR scan sends the v1 QR code to `pair_request`, which rejected it |
| QA-012 | 2026-12-25 | Pairing | Critical | Fixed | M8 | `main` `24e1808` + pairing fix, Flutter tests | v1/v2 pairing fallback was fragile for QR and manual codes; QR pairing could hang or fail on older/newer servers |

**Area values:** Pairing · Touchpad · Keyboard · Screen · Media · Files ·
Tray/System · Packaging · Performance · Docs · Security.

**Target values:** M8 · M9 · Backlog · — (unknown).

## Bug detail template

Copy this block for every entry, newest at the top of the details section.

```markdown
### QA-001 — Short title

- **Area:** Touchpad
- **Severity:** Major
- **Status:** Open
- **Target:** M8
- **Build:** commit `abc1234` / APK `1.0.0+1` / installer `PocketDesk-0.1.0-Setup.exe`
- **Device / PC:** Pixel 8, Android 16 · Windows 11 24H2, Ryzen 5 5600G
- **Network:** 5 GHz Wi-Fi, same router; RTT 4 ms
- **Frequency:** Always / 1 in 5 / once
- **Steps:**
  1. Pair the phone.
  2. Open Screen and start sharing.
  3. Drag a window from the top-left to the bottom-right.
- **Expected:** Window follows the finger and the button releases on lift.
- **Actual:** Window keeps moving after lift; a second tap stops it.
- **Evidence:** `stuck-drag.mp4` (local capture), server log lines 120–128
- **Workaround:** Tap once to release.
- **Fix:** commit `def5678` (release on `screen_stop` and pointer cancel)
- **Verified:** build `abc1234+fix`, 2026-12-19
- **Notes:** Reproduced on monitor 2 only; monitor 1 was fine.
```

## Bug details

### QA-012 — v1/v2 pairing fallback was fragile for QR and manual codes

- **Area:** Pairing
- **Severity:** Critical
- **Status:** Fixed
- **Target:** M8
- **Build:** `main` at `24e1808`; client pairing changes tested on 2026-12-25
- **Device / PC:** Flutter unit/widget tests with in-process pairing HTTP/WSS stubs and the server pairing test suite · no physical phone retest completed
- **Network:** Loopback test servers
- **Frequency:** QR pairing on old v1 servers or any server whose v2 WebSocket did not answer with `challenge`; manual pairing on v1 servers
- **Steps:**
  1. Pair with the QR tab against a v1 server, or against a server that accepts `/pair` but closes or stays silent on the v2 WebSocket.
  2. Pair with a QR code or tray code from the manual tab against a v1/v2 server.
- **Expected:** The app pairs smoothly on every combination: QR with v1, older v2 and current v2 servers; manual codes with v1 and v2 servers; no long hangs or unhandled async errors; no duplicate auth retries.
- **Actual:** QR pairing always opened the v2 WebSocket first and only fell back on a narrow set of error codes; a silent v1 server hung until the 8 s handshake timeout, and close/unsupported paths could leave an unhandled completer error. Manual entry had no legacy fallback, and `/pair` returned a legacy token alongside v2 key-pairing fields so a key-based session was not used consistently.
- **Evidence:** Flutter `PairingService.pairV2`/`ConnectionController.pair` prior to this change; tests in `mobile/test/pairing_approval_flow_test.dart`.
- **Workaround:** None reliable across server versions.
- **Fix:** `PairingService.pairWithFallback` in `mobile/lib/core/pairing.dart`: QR-sourced codes call `POST /pair` with `public_key` first and upgrade to `hello_v2` when the server returns `device_id` + `fingerprint` (discarding the legacy token); manual codes call v2 `pair_request` first and fall back to `/pair` only on protocol/transport incompatibility (`no_challenge`, `closed`, `unsupported`, `unknown_type`); wrong codes, auth failures and timeouts never retry. `pairV2` now has a 3 s challenge timeout, safe completer cleanup and maps a missing challenge to `no_challenge`. Manual-tab legacy QR codes work on the current server because LAN QR codes are accepted once by `pair_request` (QA-011).
- **Verified:** Automated: `flutter test` 43 passed on 2026-12-25, including `pairWithFallback` matrix tests (QR v2 upgrade, QR v1 token, QR wrong code no v2 retry, manual v2 success, manual fallback on all incompatibility codes, manual wrong code/timeout no `/pair` retry, `no_challenge` detection). Server: `test_legacy_pair_with_public_key_upgrades_to_v2_session` plus the pairing suite (`14 passed` in `test_r7_pairing.py`). Physical-phone pairing retest remains pending.
- **Notes:** `docs/PROTOCOL-V2.md` §5.1 describes the LAN pairing compatibility rules. No wire message was changed; `/pair` fields are additive.

### QA-011 — LAN QR code rejected by v2 `pair_request`

- **Area:** Pairing
- **Severity:** Critical
- **Status:** Fixed
- **Target:** M8
- **Build:** `main` at `7e97c51`; found during release QA on 2026-12-25
- **Device / PC:** Server-side audit + integration test · no physical phone retest completed (connected device dropped off ADB)
- **Network:** In-process WSS on loopback
- **Frequency:** Always when scanning the PC QR code with the Flutter app (v2 client)
- **Steps:**
  1. Start the server; the QR URL carries the v1 process-wide 6-digit code.
  2. Scan the QR with the Flutter app, which sends `pair_request` with its device key.
  3. Observe the pairing result.
- **Expected:** The phone pairs with the QR code and stores a v2 key-only device record.
- **Actual:** `PairingManager.consume_pair` only matched per-flow codes created by `show_pairing_code`; the v1 QR code returned `auth_failed` (`wrong pairing code`), and the Flutter client only falls back for old servers on `unknown_type`/`unsupported`/`closed`.
- **Evidence:** `server/src/pocketdesk/auth/pairing.py` `consume_pair` vs `qr_url`/`current_code`; no test covered `pair_request` with the QR code.
- **Workaround:** Tray **Show pairing code** creates a per-flow code for manual entry; QR scanning was broken.
- **Fix:** commit `59d689f` — on the LAN profile `consume_pair` also accepts and consumes the v1 QR code once (same TTL/attempt/single-use rules; relay/internet profiles still accept only per-flow codes); `PROTOCOL-V2.md` §5.1 updated. Regression tests in `server/tests/test_r7_pairing.py`.
- **Verified:** Automated: `test_lan_qr_code_is_accepted_by_pair_request_once`, `test_relay_pair_request_rejects_the_lan_qr_code`, `test_lan_qr_code_pairs_v2_once_and_reconnects` pass (`13 passed` in `test_r7_pairing.py`, 2026-12-25). Physical-phone QR scan retest remains pending.
- **Notes:** The old `POST /pair` legacy flow and QR code remain valid for the browser web client; pairing still never shares codes with approval flows.

### QA-010 — Windowed EXE aborts at startup printing the console QR

- **Area:** Packaging
- **Severity:** Blocker
- **Status:** Verified
- **Target:** M8
- **Build:** packaged `dist\PocketDesk.exe` built from `7e97c51`; reproduced 2026-12-25
- **Device / PC:** Windows 11 Pro x64, Ryzen 5 5600G · packaged one-file EXE with stdout redirected or cp1252 console
- **Network:** Loopback startup only
- **Frequency:** Always in a windowed/redirected/cp1252 console environment
- **Steps:**
  1. Launch `PocketDesk.exe` with a clean config dir (stdout redirected to a file/pipe or a cp1252 console).
  2. Watch startup and the log file.
- **Expected:** Server starts, tray icon and native status window appear, and the pairing URL/QR prints or is available from the tray.
- **Actual:** `server.start()` called `show_qr()`, and `print(qr_ascii(url))` raised `UnicodeEncodeError: 'charmap' codec can't encode characters` (or no-op/blocked when stdout is None). The unhandled exception exited startup before the tray/GUI or tray hotkey started; log showed `PocketDesk failed to start`.
- **Evidence:** `%APPDATA%\PocketDesk\logs\pocketdesk.log` traceback at `app.py:223 show_qr` via `app_runtime.py:322 start`; `PocketDesk.exe exited early with 0/1` in `packaging/smoke_exe.py`.
- **Workaround:** Run from a UTF-8 console or set `PYTHONIOENCODING=utf-8` (not available to normal installer users).
- **Fix:** commit `59d689f` — `qr_ascii(..., ascii_only=True)` fallback, skip when `sys.stdout is None`, catch output errors, and flush prints. Unit tests in `test_security_fixes.py`; `packaging/smoke_exe.py` checks native GUI startup and Quit.
- **Verified:** 2026-12-25 on commit `59d689f`: `python -m pytest tests/test_security_fixes.py -k qr` (4 passed); `packaging/smoke_exe.py` passed bundled web/TLS, auth gate, log hygiene and native status window + Quit.
- **Notes:** GUI/tray is the real pairing UI in a windowed EXE; console QR printing is best-effort for development terminals.

### QA-009 — Web screen lifecycle bugs (background, stop order, late info)

- **Area:** Screen
- **Severity:** Major
- **Status:** Verified
- **Target:** M8
- **Build:** `main` at `7e97c51`; verified against `59d689f` with headless Chrome
- **Device / PC:** Headless Chrome 159 on Windows 11 host · in-process server with fake screen
- **Network:** Loopback WSS
- **Frequency:** Always when backgrounding (visibility change), stopping during a drag/start, or receiving a late `screen_info`
- **Steps:**
  1. Start screen sharing in the web client.
  2. Hide the tab (or Stop while dragging / immediately after start).
  3. Return to the tab, or deliver a delayed `screen_info` after Stop.
- **Expected:** Backgrounding sends `screen_stop`, releases the wake lock and resumes only after returning; Stop releases `pointer_abs` before `screen_stop`; a late `screen_info` is ignored when inactive.
- **Actual:** Visibility hidden called `_stopInternal()` without `screen_stop` (server kept streaming); `stop()` sent `screen_stop` before releasing the held pointer; `handleInfo` unconditionally set `active = true` and could re-show a stopped stream; the long-press timer did not check `active`.
- **Evidence:** `server/web/screen.js` visibility handler/`stop()`/`handleInfo` and `server/web/screen_gestures.js` long timer at `7e97c51`; reproduced by the new headless-Chrome smoke.
- **Workaround:** Stop sharing manually before leaving the tab; avoid tapping during start/stop races.
- **Fix:** commit `59d689f` — send `screen_stop` on background, release pointer before stop, cancel pending gesture timers in `_stopInternal`, ignore `screen_info` when inactive, guard long-press by `active`, and bound dropped-frame sequence gaps.
- **Verified:** 2026-12-25 `server/tools/web_smoke.py` passed background pause+resume, late `screen_info` ignored, reconnect auto-resume/manual stop and no JS errors (`PASS` 16 checks).
- **Notes:** Matches the Flutter F10 behavior and QA-002 expectations.

### QA-008 — Web pinch zoom does not accumulate

- **Area:** Screen
- **Severity:** Major
- **Status:** Verified
- **Target:** M8
- **Build:** `main` at `7e97c51`; verified against `59d689f` with headless Chrome
- **Device / PC:** Headless Chrome 151 on Windows 11 host; touch events
- **Network:** No device; fake screen
- **Frequency:** Always on any pinch gesture
- **Steps:**
  1. Start screen sharing in the web client.
  2. Pinch two fingers from 100 px to 180 px apart across several touch moves.
- **Expected:** Local zoom accumulates to ~1.8×; Fit resets to `scale(1)`.
- **Actual:** Zoom was computed as `this.two.zoom (initial) * (current/previous distance)`, so each move only applied the last incremental ratio to the starting zoom; continuous pinches stayed near 1×.
- **Evidence:** `server/web/screen_gestures.js` pinch branch at `7e97c51`.
- **Workaround:** None in web; use Flutter app for zoomed control.
- **Fix:** commit `59d689f` — multiply `this.zoom` by `distance / previousDistance` and clamp 1–4.
- **Verified:** 2026-12-25 `server/tools/web_smoke.py` pinch sequence (100→144→180 px) asserts `screenView.zoom > 1.5` and Fit resets transform.

### QA-007 — Web scroll-rail fling 1000× too far

- **Area:** Touchpad
- **Severity:** Major
- **Status:** Verified
- **Target:** M8
- **Build:** `main` at `7e97c51`; verified against `59d689f` with headless Chrome
- **Device / PC:** Headless Chrome on Windows 11 host; synthetic pointer drag + release velocity
- **Network:** Loopback WSS
- **Frequency:** Always on a flick with inertia enabled
- **Steps:**
  1. Open the web client and flick the touchpad scroll rail down/up.
  2. Observe the `scroll` messages/pages moved.
- **Expected:** Fling emits bounded decaying wheel steps (tens of steps over ≤ 1.2 s).
- **Actual:** `_startFling` passed `velocity * 16` instead of `velocity * 0.016` to `_addTravel`: a 750 px/s flick became ~857 steps per 16 ms tick instead of ~0.86.
- **Evidence:** `server/web/touchpad.js` `ScrollRail._startFling` at `7e97c51`.
- **Workaround:** Disable **Rail fling momentum** in Settings.
- **Fix:** commit `59d689f` — convert px/s to per-16 ms travel with `velocity * 0.016`, clear pointer state on release, guard pointer capture calls, update ARIA slider value.
- **Verified:** 2026-12-25 `server/tools/web_smoke.py` rail drag+fling asserts scroll messages exist, direction is negative, no `move`, and total steps `< 100`; rail test passed.

### QA-006 — Web screen view crashes on start/preset (missing stats button)

- **Area:** Screen
- **Severity:** Critical
- **Status:** Verified
- **Target:** M8
- **Build:** `main` at `7e97c51`; verified against `59d689f` with headless Chrome
- **Device / PC:** Headless Chrome on Windows 11 host · in-process server with fake screen
- **Network:** Loopback WSS
- **Frequency:** Always when starting screen sharing or changing a preset in the web client
- **Steps:**
  1. Pair in the web client and tap **Share screen** (or change the quality preset while active).
- **Expected:** Screen stream starts, viewport shows frames, toolbar works.
- **Actual:** `ScreenView.refresh()` called `e.stats.classList.toggle(...)`, but no `stats` element was passed from `app_actions.js` (no toolbar stats button existed), throwing `TypeError` and aborting start/preset refresh.
- **Evidence:** `server/web/screen.js:90` and `server/web/app_actions.js` elements map at `7e97c51`.
- **Workaround:** None for web screen view; Flutter client unaffected.
- **Fix:** commit `59d689f` — add `screenStatsButton` to `index.html`, wire `elements.screenStatsButton`/`ScreenView` `stats`, hide it with active chrome, and keep `statsLine` separate.
- **Verified:** 2026-12-25 `server/tools/web_smoke.py` passed `screen_start + frames`, quality presets, tap/drag/two-finger/loupe/stats/view/background/reconnect checks with no page errors.

### QA-005 — Special keys and shortcuts overtake queued keyboard text

- **Area:** Keyboard
- **Severity:** Minor
- **Status:** Verified
- **Target:** M8
- **Build:** `milestone-8` source at commit `17563f3`; reproduced with Flutter widget test on 2026-12-18 (web path by source inspection)
- **Device / PC:** Flutter widget-test host for the mobile client; web code inspection · no physical phone or PC input injection
- **Network:** No network (widget test)
- **Frequency:** Timing-dependent: a special key or shortcut is tapped while queued text chunks are still draining (`55 ms` per chunk)
- **Steps:**
  1. Connect a client and open the Keyboard tab.
  2. Enter or paste enough text to queue more than one `text` message (for example 300 characters → 256 + 44).
  3. Before the queue drains (within `55 ms` per pending chunk), tap a special key such as `Del` or a shortcut chip such as `Alt+Tab`.
- **Expected:** All queued text chunks are sent before the later key or shortcut, preserving the order entered in the text field.
- **Actual:** Text is paced at 55 ms per message, but `key` and `hotkey` messages are sent immediately and bypass the text queue. In the Flutter widget test, entering 300 synthetic characters and immediately tapping `Del` sent `text:256`, `key:delete`, `text:44` instead of `text:256`, `text:44`, `key:delete`. On the PC, `Del` therefore acts on partial text and the remaining text is inserted afterward; a shortcut similarly acts on earlier content.
- **Evidence:**
  - Flutter: `mobile\lib\features\keyboard\keyboard_screen.dart:89-117` splits text into 256-character chunks and sends one message per `55 ms`; `_sendKey` (`:119-130`) and `_sendHotkey` (`:142-144`) call `send` directly, and the shortcut/key buttons call them at `:179-182` and `:202`.
  - Web: `server\web\keyboard.js:158-183` uses the same 55 ms pacing; shortcut clicks (`:50-53` → `sendHotkey` at `:31-35`) and keybar clicks (`:94-100`) send immediately. Enter and empty-field Backspace are queued (`:118-129`), so those two do not overtake; other keybar keys and shortcuts do.
  - Temporary widget test (`mobile\test\qa_temp_test.dart`, run with `flutter test --no-pub test\qa_temp_test.dart` on 2026-12-18, then deleted): 300 synthetic characters followed immediately by `Del` produced send order `text:256`, `key:delete`, `text:44`. The test asserted and confirmed that buggy order; no typed content is recorded here.
  - Server dispatch is sequential in WebSocket arrival order (`server\src\pocketdesk\transport\ws_server.py:274`, dispatch at `:660-668`), so client send order becomes PC input order.
- **Workaround:** Let queued text drain before tapping special keys or shortcuts — about `55 ms` per queued 256-character chunk (roughly 0.4 s after pasting 2,000 characters).
- **Fix:** commit `622e2ec` — Flutter `_sendKey`/`_sendHotkey` and web `keyboard.js` shortcut/keybar actions now go through the same ordered input queue as `text`/`key`/`hotkey`; regression test `mobile/test/keyboard_screen_test.dart`.
- **Verified:** 2026-12-18 on `622e2ec`: `flutter test` (16 passed) and `node --check server/web/*.js`; QA-005 widget test sends `text:256`, `text:44`, then `hotkey` in order.
- **Notes:** Affects both Flutter and web. Flutter's Return key (`onSubmitted` at `keyboard_screen.dart:161-163`) is already queued via `_enqueue`, so it keeps order. Suggested fix: send keys and hotkeys through the same ordered queue as text (or wait until the queue is empty before sending them directly), and add a send-order regression test.

### QA-004 — Flutter keyboard desyncs after text is entered while disconnected

- **Area:** Keyboard
- **Severity:** Major
- **Status:** Verified
- **Target:** M8
- **Build:** `milestone-8` source at commit `17563f3`; reproduced with Flutter widget test on 2026-12-18
- **Device / PC:** Flutter widget-test host for the mobile client · fake `DeskClient`; no physical phone or PC input
- **Network:** No network (simulated offline send rejection); reconnect path from production `DeskClient` source
- **Frequency:** Always when text is entered while the client is offline/reconnecting and then edited after reconnect
- **Steps:**
  1. Connect, open the Keyboard tab and confirm edits are sent to the PC.
  2. Lose the connection so the app shows the reconnect banner; type into the still-enabled text field while offline.
  3. Let the same `DeskClient` auto-reconnect, or tap Retry, then append or delete characters in the field.
- **Expected:** Text entered while offline is either delivered once the connection returns, or discarded together with clearing the field. Later edits must not assume the PC received undelivered text.
- **Actual:** The field keeps the unsent text and `_lastText` is advanced to it, while `_pump` clears the pending queue when `send` returns `false`. After reconnect, appending one character sent only that one-character `text` message; the earlier text was never delivered. Clearing the field after reconnect emits one `backspace` per unsent character, which can delete existing text in the PC's focused window even though the PC never received the typed text. Manual Retry has the same result because `KeyboardScreen` state survives the client swap.
- **Evidence:**
  - `mobile\lib\features\keyboard\keyboard_screen.dart:66-87` computes each delta against `_lastText`, sets `_lastText = next` (`:81`), and enqueues backspaces/text; `_pump` (`:100-117`) calls `send` and on anything other than `true` executes `_queue.clear()` without resetting `_controller.text` or `_lastText`. The `TextField` stays enabled (`:152-164`), and `KeyboardScreen` has no `didUpdateWidget` reset.
  - `DeskClient.send` returns `false` while `_ready` is false (`mobile\lib\core\client.dart:248-252`). Auto-reconnect sets `_ready = false` and reuses the same instance (`:191-227`), then processes `hello_ok` on that instance (`:143-150`). `ConnectionController` keeps the same client in state (`mobile\lib\state\connection.dart:134-193`, `onHello` at `:147-157`); `HomeShell` passes it to the pages inside an `IndexedStack` (`mobile\lib\features\home\home_shell.dart:28-35`, `:106-108`), so tab state persists.
  - Temporary widget test (`mobile\test\qa_temp_test.dart`, run with `flutter test --no-pub test\qa_temp_test.dart` on 2026-12-18, then deleted): with a fake `DeskClient` returning `false` for sends, entering a 5-character synthetic string sent nothing. After the fake began accepting sends (simulating reconnect), appending one character sent exactly one `text` message containing only the appended character. The test asserted and confirmed this buggy behavior; no typed content is recorded here.
  - Web contrast: `server\web\app.js:99-106` disables `textInput` and calls `keyboard.clearText()` when not ready; `server\web\keyboard.js:185-193` clears the input value, `textValue`, queue and timer. Web therefore does not keep the stale field prefix.
- **Workaround:** Do not type while the reconnect banner is showing. If text was entered while offline, force-close and reopen the app so the local field and baseline reset without sending backspaces; avoid appending to or clearing the stale field after reconnect (clearing it sends backspaces to the PC for text the PC never received).
- **Fix:** commit `622e2ec` — `HomeShell` passes connection status to `KeyboardScreen`; the field is disabled while offline, local field/baseline/queue reset on disconnect/reconnect, and a failed send clears local state; web `keyboard.js` also clears the field/baseline on failed send. Regression tests in `mobile/test/keyboard_screen_test.dart`.
- **Verified:** 2026-12-18 on `622e2ec`: offline input, reconnect, and failed-send widget tests pass; `flutter test` 16 passed.
- **Notes:** `_lastText` represents "what the phone field contained", not "what the PC received". Suggested fix: only advance the sent baseline after a successful send and retain the queue for flush on reconnect (or discard both queue and local field state when disconnected); disable the field while offline and reset keyboard sync state when the client changes. Add a widget test covering offline input → reconnect → edit/delete.

### QA-003 — Screen taps use another client's monitor geometry

- **Area:** Screen
- **Severity:** Major
- **Status:** Verified
- **Target:** M8
- **Build:** `milestone-8` source at commit `17563f3`; reproduced in-process on 2026-12-18 with a fake two-monitor screen source
- **Device / PC:** Two in-process WSS clients on a Windows 11 host · real `PynputMouse` with a fake controller (no OS clicks); temp config dir under `%LOCALAPPDATA%\Temp\opencode`
- **Network:** In-process aiohttp WSS server on loopback only
- **Frequency:** Always when two clients stream different monitors; persists after the second client stops streaming
- **Steps:**
  1. Run the server with monitor 1 at `(0, 0, 320, 180)` and monitor 2 at `(320, 0, 320, 180)`.
  2. Connect clients A and B; have A start streaming monitor 1 and wait for frames.
  3. Have B start streaming monitor 2 and wait for frames.
  4. Send `tap_abs` at `x=0.5, y=0.5` from A.
  5. Send `screen_stop` from B, then send the same `tap_abs` from A again.
- **Expected:** A's tap maps into A's streamed monitor 1 at `((160, 90), 'left', 1)`, and keeps doing so after B stops.
- **Actual:** A's tap lands at `((480, 90), 'left', 1)` on monitor 2 both while B is streaming and after B stops. The server authorizes the tap against A's streamer, but `tap_abs` computes its coordinates from a single process-global rectangle that was last written by B's streamer.
- **Evidence:**
  - Temporary repro script `%LOCALAPPDATA%\Temp\opencode\qa_multi_screen_check.py` (outside the repo, not committed) output: `controller clicks while both streaming: [((480, 90), 'left', 1)]`; expected monitor-1 click `((160, 90), 'left', 1)`; `actual click: ((480, 90), 'left', 1)`; `actual click for client A after client B stopped: ((480, 90), 'left', 1)`.
  - `PynputMouse` stores one `_screen_rect` for the whole process (`server\src\pocketdesk\input\mouse.py:75-79`), and `tap_abs` reads only that field (`:110-119`).
  - Every connection's `ScreenStreamer` writes that shared rect through `lambda rect: self.injectors.mouse.set_screen_rect(*rect)` (`server\src\pocketdesk\transport\ws_server.py:498-511`). Geometry is emitted on stream start and after monitor/scale changes (`server\src\pocketdesk\screen\streamer.py:150-165`, `:172-199`).
  - `_dispatch` checks the requesting connection's `screen_state.streamer` and `streamer.rect` (`ws_server.py:637-640`) but then calls shared `mouse.tap_abs(...)` without passing that rect. `_stop_screen` (`:553-559`), streamer stop (`streamer.py:200-207`) and connection cleanup (`ws_server.py:403-415`) never restore or clear the global rect; only another streamer geometry update overwrites it.
- **Workaround:** Use screen control from one client at a time; if another client has streamed a different monitor, restart A's stream (or change its monitor away and back) so A re-emits its geometry before tapping.
- **Fix:** commit `622e2ec` — geometry is now stored per connection (`_ScreenState.screen_rect`) and updated from that connection's streamer `on_geometry`; `tap_abs`/`pointer_abs` pass the requesting connection's active rect to `PynputMouse` (shared `_screen_rect` removed); monitor changes clear the rect until new geometry arrives, and stop/disconnect clears it.
- **Verified:** 2026-12-18 on `622e2ec`: `tests/test_screen.py::test_tap_abs_uses_each_clients_monitor_rect` (two clients on monitors 1/2, including after B stops) passes; full `pytest` 172 passed.
- **Notes:** Wrong-monitor clicks continue even when A is the only remaining streaming client. Suggested fix: keep geometry per streamer/connection instead of on the shared mouse injector, and pass the authorized streamer's `rect` into `tap_abs` for each call. Add a server test with two clients on different monitors, including after one sends `screen_stop` or disconnects.

### QA-002 — Screen view stays active after the stream is gone

- **Area:** Screen
- **Severity:** Major
- **Status:** Verified
- **Target:** M8
- **Build:** `milestone-8` source at commit `17563f3`; Flutter behavior reproduced with widget test on 2026-12-18 (web path by source inspection)
- **Device / PC:** Flutter widget-test host for the mobile client; web source inspection · no physical phone or PC input injection
- **Network:** No network (widget test); reconnect path from production `DeskClient` source
- **Frequency:** Always if the connection reconnects while a stream was active; also after a stream error (`not_available` / `internal`)
- **Steps:**
  1. Connect the Flutter client, open **Screen**, tap **Share screen** and wait for frames.
  2. Drop the connection until the client auto-reconnects (same `DeskClient`), or trigger a server-side stream failure.
  3. Observe the button/label, then tap the screen view.
- **Expected:** After reconnect, either resume streaming automatically per M8 F10, or reset to **Share screen** until the user starts a new stream. `tap_abs` must not be sent unless the server has an active streamer. A stream error returns the view to inactive and surfaces the error.
- **Actual:** Flutter stays in the active state: the button still says **Stop**, the "Tap to click" hint remains, and taps send `tap_abs` without any new `screen_start`. The new server connection has no active streamer, so it rejects each tap with `forbidden`; Flutter stores that text in `state.error`, but the banner is hidden while status is connected, so the taps appear to do nothing. Web resets on disconnect (`app.js:105`) but also stays active on a mid-stream `internal` error.
- **Evidence:**
  - Flutter keeps local `_active` (`mobile\lib\features\screen\screen_screen.dart:30`). `didUpdateWidget` resets it only when `oldWidget.client != widget.client` (`:39-46`); `_start` sets active and sends `screen_start` without checking the send result (`:83-97`); `_stop` toggles only local state (`:99-102`). `_tap` has no `_active` guard (`:104-114`, gesture at `:183-194`), so even after a manual Stop the last frame stays visible and tapping it still sends `tap_abs` (server replies `forbidden`).
  - Reconnect lifecycle: `DeskClient` handles `hello_ok` and reconnects on the same instance (`mobile\lib\core\client.dart:143-150`, `:191-227`). `ConnectionController` creates the client once per connect and `onHello` only updates state (`mobile\lib\state\connection.dart:134-193`, particularly `:147-157`). `HomeShell` passes the same `state.client` into `IndexedStack` pages (`mobile\lib\features\home\home_shell.dart:28-35`, `:106-108`), so `ScreenScreen.didUpdateWidget` sees identical clients and keeps `_active = true`.
  - Server: each WebSocket gets a fresh `_ScreenState()` (`server\src\pocketdesk\transport\ws_server.py:261`); there is no stream auto-resume on reconnect. `tap_abs` requires the connection's own active streamer with a rect, otherwise it sends `forbidden` (`ws_server.py:637-644`). Streamer errors (`not_available`, `internal`) stop the loop (`server\src\pocketdesk\screen\streamer.py:185-193`) but Flutter's `_handleJson` only forwards the error to `onError` (`client.dart:161-180`) → `ConnectionController.onError` sets `state.error` (`connection.dart:166-169`); nothing resets `ScreenScreen`. `HomeShell` shows the banner only when `status != connected` (`home_shell.dart:90-97`).
  - Web comparison: disconnect resets the view (`server\web\app.js:99-106`, `screen.js:66-74`), but `ScreenView.handleError` resets only for `not_available` (`server\web\screen.js:95-100`), so an `internal` stream failure leaves `active = true` and the Stop button/gestures active.
  - Temporary widget test (`mobile\test\qa_temp_test.dart`, run with `flutter test --no-pub test\qa_temp_test.dart` on 2026-12-18, then deleted): with a fake `DeskClient`, tapping **Share screen** sent one `screen_start` and showed **Stop**; rebuilding `ScreenScreen` with the same client instance (what `HomeShell` does when `onHello` restores connected status) kept **Stop**, and tapping the view emitted `tap_abs` with zero new `screen_start`. The test asserted and confirmed this buggy behavior.
- **Workaround:** Tap **Stop**, then **Share screen** to send a fresh `screen_start` on the current connection; after a stream error, do the same once capture is available again.
- **Fix:** commit `622e2ec` — `HomeShell` passes connection status to `ScreenScreen`; reconnect/disconnect/client/availability changes reset active state and frames; `tap_abs` is gated on active+connected and cleared on Stop; `DeskClient.serverErrors` lets `ScreenScreen` reset and surface `not_available`/`internal`. Web `ScreenView.handleError` resets on `internal` too.
- **Verified:** 2026-12-18 on `622e2ec`: `mobile/test/screen_screen_test.dart` covers reconnect reset, manual Stop, and `internal` error reset; `flutter test` 16 passed; web JS passes `node --check`.
- **Notes:** Auto-resume itself is planned M8 F10 work (`docs\M8-PLAN.md:207-209`); the defect here is that Flutter retains a stale active UI when no stream exists and then sends taps the server must reject. Suggested interim fix: reset screen state on disconnect/stream error/client change, gate gestures on active stream state, and clear or disable the last frame after stop; then implement F10 auto-resume only for streams that were active. Cover reconnect, manual Stop, and `not_available`/`internal` error paths with widget tests.

### QA-001 — Click buttons and other input stop working after typing text

- **Area:** Touchpad
- **Severity:** Critical
- **Status:** Fixed
- **Target:** M8
- **Build:** `PocketDesk 0.1.0`, `dist\PocketDesk.exe` built 2026-12-18 10:16:04 (bug still present in `milestone-8` source at `server\src\pocketdesk\input\keyboard.py:106-112`)
- **Device / PC:** Android phone client paired as `PocketDesk phone` (model/OS and client app not recorded in server log) · Windows 11 Pro 10.0.26300, Ryzen 5 5600G
- **Network:** Same-LAN Wi-Fi; server log shows repeated client reconnects during the session
- **Frequency:** Always after a `type_text` message has been injected once in the server process; 442 failed injections logged between 13:25:33 and 13:58:37 on 2026-12-18
- **Steps:**
  1. Start packaged server `dist\PocketDesk.exe` and connect the phone.
  2. Use Touchpad click buttons, scroll, zoom and Keyboard keys — injection works.
  3. Send any text from the Keyboard tab (`ws_server.py:660-661` → `keyboard.type_text()`).
  4. Press any Touchpad click button, then use backspace, scroll, zoom or a named key.
- **Expected:** Clicking, backspacing, scrolling, zooming and key presses keep working after text is typed.
- **Actual:** Click buttons stop clicking; backspace (and other named keys), scroll and zoom also fail. Cursor movement still works (it uses `SetCursorPos`, not `SendInput`). The server logs `input injection failed` and sends `error: internal` to the client. Reconnecting does not help — the server process must be restarted.
- **Evidence:**
  - Server log: `%APPDATA%\PocketDesk\logs\pocketdesk.log` (8,391 lines; last write 2026-12-18 13:58:37). Process: `dist\PocketDesk.exe` PIDs 3068/8164, started 2026-12-18 11:35:33.
  - First failure on 2026-12-18 at `13:25:33,369` (ERROR at log line 4766): `ws_server.py:626` → `input\mouse.py:88 click` → `pynput\mouse\_base.py:124 click` → `:91 press` → `pynput\mouse\_win32.py:113 _press` → `ctypes.ArgumentError: argument 2: TypeError: expected LP__Input instance instead of pointer to INPUT`. Last failure at `13:58:37,796` (ERROR at line 8384), same exception. The client reconnected at `13:37:00` and again at `13:57:47`; failures continued on the same server process.
  - Failures on 2026-12-18: 442 total — key 130, scroll 125, zoom 97, click 87, down 1, up 1, `tap_abs` 1. All are the same `ctypes.ArgumentError` at pynput's `SendInput` call.
  - Backspace specifically: the Flutter client sends each deletion as `{t: "key", k: "backspace", a: "press"}` (`mobile\lib\features\keyboard\keyboard_screen.dart:82-84`; web equivalent in `server\web\keyboard.js:128,152`). `ws_server.py:663` → `keyboard.py:146` routes that through pynput, so it hits the same `ArgumentError`; the 9 failures at `13:57:55–13:58:37` are this `keyboard.py:146 key` path.
  - Root cause: `_send_units_windows()` in `server\src\pocketdesk\input\keyboard.py:106-112` overwrites `ctypes.windll.user32.SendInput.argtypes` with `[UINT, POINTER(local _Input), c_int]` on the shared cached `SendInput` function. pynput (`pynput\_util\win32.py:127-132`) had set that same function to `(UINT, c_voidp, c_int)` and later passes `byref(pynput INPUT)`, which ctypes now rejects because it expects the local `LP__Input` class.
  - Reproduced without injecting input: in the server venv, setting `SendInput.argtypes` to a local `_Input` pointer and calling pynput's `SendInput(0, byref(INPUT), sizeof(INPUT))` raises the exact same `ctypes.ArgumentError`.
  - The same exception also appears in this log on 2026-12-15 (113 times from 20:08:49), alongside a separate `TypeError: 'NoneType' object is not iterable` mouse-move failure (524 occurrences at `pynput\mouse\_base.py:111`); that move error is not part of this entry.
- **Workaround:** Restart `PocketDesk.exe` to reset `SendInput.argtypes`; input works again until the next text is typed. Avoid sending text from the Keyboard tab if clicks/backspace are needed.
- **Fix:** commit `622e2ec` — `_send_units_windows` now uses a private `ctypes.WinDLL("user32")` handle, so `ctypes.windll.user32.SendInput` used by pynput is never mutated; the prototype is saved/restored around the call.
- **Verified:** _Automated regression test `test_send_units_uses_private_windll_and_restores_prototype` passes on `622e2ec`; rebuilt `dist\PocketDesk.exe` (2026-12-18 18:57) passes the packaged smoke (web/QR/WSS/screen/file/tray). Physical typing-then-click/backspace retest on the rebuilt EXE is still required._
- **Notes:** `type_text` itself keeps working because `_send_units_windows()` re-applies its own `argtypes` on every call — so typed characters arrive, but deleting them with backspace (a pynput named key) fails. Enter, Del and shortcuts also fail for the same reason. The log has no success entry for `type_text`, so the exact text send before 13:25:33 is not recorded. Suggested fix: do not leave the shared `SendInput.argtypes` pointing at the local `_Input` type — restore the previous `argtypes`/`restype` after the call or use a `c_voidp` prototype with `byref(inputs)`, and add a regression test that calls `type_text()` followed by a pynput action (including backspace).

## QA cycle: Milestone 8

Scope and expected behaviour: [`M8-PLAN.md`](M8-PLAN.md) and
[`FEATURES.md`](FEATURES.md) F8–F10. Use the manual checklist in
[`TESTING.md`](TESTING.md) as the baseline and add the M8 cases below.

**M8 focus areas**

- [ ] Scroll rail: drag, fling, stop, direction, haptics, no cursor movement, both orientations
- [ ] Scroll rail: 10 s continuous drag does not trigger `rate_limited`
- [ ] Screen Control mode: tap, long-press, drag, two-finger scroll, two-finger tap, pinch
- [ ] Screen View mode: pan/zoom only; no pointer messages sent
- [ ] Precision loupe: tap accuracy at 2× and 4× zoom; loupe does not clip at edges
- [ ] `pointer_abs` release on lift, `screen_stop`, monitor change, background and Wi-Fi drop
- [ ] Quality presets: Smooth / Balanced / Sharp / Custom persist and apply
- [ ] Cursor visible in frames; secure desktop, lock screen and sign-in path is implemented but needs real Windows verification
- [ ] Idle stream: static desktop drops CPU; content change resumes without a visible freeze
- [ ] Fullscreen, landscape lock and wake lock; all release on stop/background
- [ ] Reconnect auto-resume only if streaming was active; manual stop stays stopped
- [ ] Multi-monitor: switch while idle and mid-drag; tap mapping stays correct
- [ ] 30-minute soak: memory stable, no frame backlog, no stuck buttons
- [ ] Regression: pairing, touchpad, keyboard, media, file upload, tray, panic hotkey
- [ ] Packaging regression: installed EXE, firewall rule, uninstall keeps `%APPDATA%\PocketDesk`

**Builds to test**

- Flutter debug APK (`flutter build apk --debug`) and the signed release APK on
  a physical Android phone.
- Packaged server `dist\PocketDesk.exe` and the Inno Setup installer on
  Windows 10 and Windows 11.
- Web client from the packaged server in Chrome on Android.

## Physical-device acceptance procedure (to run before public beta)

Do not fill in results until a person runs the steps. Record device model, OS
build, app version/commit, server version/commit, network, date, pass/fail,
and evidence location for every run. Do not commit large captures or secrets.

### Windows 10 and Windows 11 clean-machine install/uninstall

Use a clean VM or spare PC for each OS, with no Python installed and no prior
PocketDesk data. Repeat the whole list on Windows 10 x64 and Windows 11 x64.

1. Confirm no `PocketDesk` service, firewall rule or startup shortcut exists.
2. Run `PocketDesk-<version>-Setup.exe`; accept UAC; choose desktop and
   Start-with-Windows.
3. Confirm `Program Files\PocketDesk` has the EXE and uninstaller; confirm one
   Start-menu, desktop and Startup shortcut.
4. Confirm exactly one firewall rule `PocketDesk Server (installed)` is inbound,
   TCP 8765, profile **Private**, program is the installed EXE.
5. Start PocketDesk; confirm tray icon, log file under `%APPDATA%\PocketDesk`,
   and `https://127.0.0.1:8765/` serves the web client.
6. Reboot with Start with Windows and confirm the tray returns.
7. Run the installer again (upgrade/reinstall); confirm one service, one firewall
   rule, one startup entry, and data preserved.
8. Uninstall; confirm program files, shortcuts, startup entry and firewall rule
   are gone. Confirm `%APPDATA%\PocketDesk` and `%USERPROFILE%\PocketDesk\Received`
   remain.
9. Also test the portable EXE firewall prompt: allow **Private** only.

### Android phone + Windows PC

Record every step as pass/fail with evidence. Use a non-guest 5 GHz Wi-Fi.

1. **Fresh installation:** install the signed release APK on a clean phone;
   open it and confirm no crash and no stored pairing.
2. **QR scanning:** tray **Show pairing QR**, scan camera QR; confirm pairing
   completes in under 3 seconds.
3. **Manual pairing fallback:** hide/deny camera; enter address, port, code and
   full 64-character fingerprint; confirm pairing.
4. **Certificate pinning:** restart server after changing certificate (or use a
   second PC); confirm app rejects the old pin and requires re-pairing.
5. **Touchpad movement:** drag one finger; confirm cursor follows smoothly.
6. **Click and drag:** tap, double-tap, hold-drag, left/middle/right buttons;
   confirm no stuck button after lift.
7. **Keyboard and Unicode:** type `Hello, World! ñ 😀` in Notepad; confirm
   backspace, Enter, arrows, sticky Ctrl+C and Win+D.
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
    hostile filename and `payload.exe`.
16. **Revocation:** revoke the phone from the tray; confirm live socket closes
    and reconnect fails.
17. **Panic:** press `Ctrl+Alt+Shift+P`; confirm all clients disconnect and the
    server pauses until tray Resume.
18. **Windows reboot:** with Start with Windows, reboot; confirm tray and
    pairing survive; retest touchpad and screen.
19. **Uninstall and data preservation:** uninstall; confirm data stays, then
    reinstall and confirm pairing/settings are usable.

### Network testing

| Network case | Expected | Result / evidence |
|---|---|---|
| Same 5 GHz Wi-Fi | Pair, control, screen ≥ 10 fps, upload work | Not run |
| Wi-Fi disconnect/reconnect | Reconnect within 10 s, no re-pair, auto-resume active stream | Not run |
| DHCP address change | Old pin rejected after new certificate/QR; re-pair works | Not run |
| Phone on cellular, PC on home Wi-Fi (relay) | Experimental; needs hosted relay and approved deployment | Not run; blocked on hosting decision |
| Relay restart and recovery | PC re-registers with same stable route id; phone reconnects | Not run on two networks |
| Different networks | Relay test only; record NAT/firewall details | Not run |

## Known limitations (not bugs)

These are accepted for now; do not file them as new bugs unless behaviour
regresses.

- The scroll rail is **relative** — the thumb springs back because the PC does
  not expose per-app scroll position.
- Screen streaming is JPEG only; H.264/WebRTC and WebP are not implemented.
- The server is Windows-only; macOS/Linux support is post-v1.
- The installer and EXE are unsigned, so SmartScreen shows an "unknown
  publisher" warning.
- iOS builds are not verified; physical-device camera/QR checks remain manual
  release gates.
- Clipboard sync and PC→phone file transfer are not implemented.

## Deferred / accepted from the 2026-12-19 architecture audit

Fixed in the same pass (with regression tests): pairing QR no longer kept in
`%APPDATA%`; owner-only ACLs for tokens/cert/key on Windows; `bind_address`
validated to private/loopback/unspecified; reserved Windows names such as
`CON.tar.gz` rejected; out-of-range monitor returns `bad_message`; screen JPEG
cap raised to 512 KiB (PROTOCOL §1); frames skipped when the send buffer is
full; shared JPEG encode buffer race removed; single-pass token authentication
with throttled last-seen writes; file-transfer/token/settings I/O off the event
loop; web caps/cancel fixes; Flutter screen input pacing, haptics, sticky-key
reset and pairing timeouts; docs drift.

Deferred or accepted for now (do not refile unless scope changes):

| Item | Decision | Reason |
|---|---|---|
| Web client M8 parity (scroll rail, Control/View, loupe, presets, stats, fullscreen) | Implemented 2026-12-23; browser bugs QA-006–QA-009 fixed 2026-12-25 | Automated headless-Chrome smoke `server/tools/web_smoke.py` passes 16 checks; physical Android browser QA is still manual. |
| Flutter precision loupe, quality presets, stats, wake lock, background pause/auto-resume, per-device settings | Implemented 2026-12-23; physical QA pending | Widget/unit tests pass locally; real-device wake lock, background and loupe accuracy need manual checks. A connected test phone dropped off ADB before the live pass finished. |
| First-connection notification Disconnect/Revoke buttons | Deferred | `pystray` notifications have no action buttons; the tray menu already provides both actions. A Win32 toast library would be a new dependency (needs approval). |
| Runtime DHCP IP-change cert regeneration | Deferred — Backlog | Cert regenerates on next start; live rotation needs restarting the TLS listener and a re-pair UX. |
| Hash-pinned lockfile in `server/` | Deferred | Requires network access to generate hashes; dependency bounds are pinned in `pyproject.toml`. Revisit in CI/backlog. |
| Frames above 1 MiB close with 1009 | Won't fix | Bounded-memory transport guard, documented in PROTOCOL §1. |
| Touchpad double-tap sends two `n:1` clicks | Won't fix | Produces the same OS double-click without adding a 300 ms single-click delay. |
| Server files over 400 lines (`ws_server.py`, `messages.py`, `cursor.py`, large tests) | Deferred — refactor | Behaviour-neutral split should be its own commit; the Flutter screen feature was split into `screen_screen.dart`, `screen_controls.dart`, `screen_input.dart`, `screen_pointer.dart`, `screen_viewer.dart` and `screen_system_ui.dart` here. |
| Android release signing / iOS build | Deferred — release gates | Unsigned debug APK is fine for M8 QA; release signing/iOS need hardware and store decisions. |
