# Milestone 8 — Precision control & screen view 2.0 (plan)

**Status (2026-12-19):** in progress. Protocol, server `pointer_abs`/cursor/idle,
Flutter scroll rail and most of the screen Control/View toolbar are landed;
web M8 parity, precision loupe, quality presets, stats, wake lock, background
pause/auto-resume, per-device settings and physical-device/soak QA remain.
`ROADMAP.md` tracks the live checklist; `FEATURES.md` F8–F10 remain the
acceptance contract.

## Goal

Make the phone feel like a real trackpad and remote: a dedicated scroll rail
for precise scrolling, and a screen view that can actually operate the PC
(drag, scroll, precise taps, fullscreen, quality control) without draining the
battery when the desktop is idle.

## Scope

**Must ship**

| ID | Feature | Why |
|---|---|---|
| F8 | Touchpad scroll rail | Two-finger scroll is imprecise and conflicts with pinch; a rail is discoverable and works one-handed. |
| F9 | Screen view control 2.0 | Today the stream is tap-only. Drag, scroll, precision aiming and a control toolbar make it a real remote desktop. |
| F10 | Streaming quality & lifecycle | Cursor is invisible, static screens burn CPU, and the stream dies on reconnect/background. |

**Stretch (only after F8–F10 are green)**

- Three-finger tap = middle click; three-finger swipe up/down = Task View /
  Show desktop.
- Picture-in-picture screen preview while using the touchpad.
- WebP frame type `0x03` with JPEG fallback (benchmark first; encode cost may
  outweigh the bandwidth win).
- Text clipboard sync — privacy-sensitive; treat as an M9 candidate, not a
  checkbox here.

**Non-goals:** H.264/WebRTC, audio streaming, gamepad, PC→phone file transfer,
internet relay, macOS/Linux capture.

## 1. F8 — Touchpad scroll rail

### Problem

The touchpad scrolls only with a two-finger drag. It is hard to control
precisely, competes with pinch-to-zoom, and gives no visual affordance that
scrolling exists.

### Design decision: relative rail, not a position-accurate scrollbar

The PC does not report scroll position for arbitrary apps, so a classic
scrollbar thumb would lie. Ship a **relative rail**: a visible track and thumb
on the right edge; the thumb springs back to centre on release. It looks and
feels like a scrollbar without pretending to know where the page is.

### Behaviour

- **Placement:** right edge of the touchpad surface. 48 dp hit zone, 10 dp
  visible track, 40 dp rounded thumb. The touchpad surface shrinks so the rail
  never overlaps cursor movement.
- **Direct manipulation:** drag down scrolls the page down (`scroll` with
  `dy < 0`), drag up scrolls up. This is independent of `natural_scrolling`;
  two-finger scroll keeps the existing natural/traditional setting.
- **Scale:** one wheel step per ~12 dp of travel, multiplied by
  `scroll_speed`. Fractional steps are accumulated, never truncated per event.
- **Fling:** track velocity on release; decay exponentially (~0.92 per 60 Hz
  frame), stop below 1 step/s or after 1.2 s. Touching the rail stops it.
- **Rate limit:** send at most one `scroll` message per 16 ms and keep the
  pointer bucket well under 200 msg/s. Haptic tick every 3 wheel steps, not
  every message.
- **Accessibility:** semantics label "Scroll", `increase`/`decrease` actions,
  visible focus ring; TalkBack/VoiceOver can operate it.
- **Settings:** rail speed 0.5–2× (default 1), inertia on/off (default on),
  show rail (default on), haptics inherited from the global setting.
- **Protocol:** none — reuse `scroll`.

### Implementation notes

- Flutter: new `lib/features/touchpad/scroll_rail.dart` with a pure
  `ScrollRailController` (accumulation, direction, fling simulation) so the
  maths is unit-testable. Compose it with the existing `_TouchpadSurface` in a
  `Stack`/`Row`; do not add rail gestures to the surface's `Listener`.
- Web: add the rail element in `index.html`/`style.css` and pointer/touch
  handlers in `touchpad.js`; share the same constants as Flutter.
- Keep the rail usable in portrait and landscape; in very short landscape
  layouts reduce the visual width, not the hit zone.

## 2. F9 — Screen view control 2.0

### Problem

The current screen view only taps (`tap_abs`), long-presses for right click and
pinches locally. There is no drag, no scroll, no precision aid, and no way to
switch quality or go fullscreen.

### Modes

A compact **Control / View** segmented control in the toolbar removes gesture
ambiguity:

| Gesture | Control mode (default) | View mode |
|---|---|---|
| Tap | Left click | Nothing |
| Long-press 500 ms | Right click | Nothing |
| One-finger drag | PC drag: `pointer_abs` down → move → up | Pan the zoomed image |
| Two-finger drag | Scroll (`scroll`) | Pan the zoomed image |
| Two-finger tap | Right click | Nothing |
| Pinch | Local zoom only | Local zoom only |

`Fit` and `1:1` buttons reset the local transform. Pinch never changes the PC
zoom level.

### Precision loupe

A toolbar toggle shows a 120 dp, 2× magnifier above the finger with a
crosshair. Taps and drags land at the crosshair; a haptic click confirms the
press. This solves the "finger covers the target" problem at 2× zoom without
stealing the long-press gesture.

### Toolbar

- Left / middle / right click buttons. These send `click` at the current PC
  cursor position; taps on the image use `tap_abs`.
- Scroll up/down (press-and-hold repeats).
- Collapsible quick-key row: Esc, Tab, Enter, Backspace, arrows, sticky
  Ctrl/Alt/Shift/Win. Sends existing `key`/`hotkey` messages.
- Monitor picker, quality preset, fullscreen, stats.
- Toolbar auto-hides in fullscreen after 3 s; tap to reveal.

### Protocol addition: `pointer_abs`

```json
{"t":"pointer_abs","a":"down|move|up","x":0.0,"y":0.0,"b":"left|right|middle"}
```

- `x`, `y` are normalized inside the streamed monitor rect from the last
  `screen_info` (same mapping as `tap_abs`).
- Only valid while streaming; otherwise `error: forbidden`.
- `b` is required on `down`, optional on `move`/`up`; the server tracks the
  pressed button per connection. `move`/`up` without a preceding `down`, or a
  second `down` while a button is held, → `bad_message`.
- The server releases the button on `up`, `screen_stop`, monitor change, or
  disconnect so no button can stick.
- `tap_abs.b` gains `middle` (additive). `pointer_abs` counts in the **pointer**
  rate-limit bucket.
- Additive message type, `v = 1`; older peers answer `unknown_type` and stay
  connected. Update `PROTOCOL.md` §4.1 and §8 before code.

### Implementation notes

- Server: validate ranges, route through the same injector as `tap_abs`,
  clamp to the monitor rect, release on stop/disconnect. Unit and WS tests.
- Flutter: extract gesture recognition from `ScreenScreen` into a controller
  with tests. Use `InteractiveViewer` transformation-aware coordinates; map
  through the rendered image rect, not the widget box, so letterboxing and
  zoom stay accurate.
- Web: canvas rect mapping already handles CSS scale; add drag/scroll and the
  same mode switch. Reuse `touchpad.js` scroll constants.

## 3. F10 — Streaming quality & lifecycle

### Cursor visibility

`mss` in this version supports `with_cursor` only on Linux, so composite the
Windows cursor in `screen/capture.py`:

- `GetCursorInfo` + `GetIconInfo` + `DrawIconEx` via `ctypes` into the BGRA
  buffer before resize (handle alpha and hotspot).
- Fallback to a small high-contrast ring if icon compositing fails.
- Server config `screen_capture_cursor` (default on). Secure desktop, lock
  screen, sign-in and UAC support is a required product feature implemented
  through the service/agent architecture; it requires LocalSystem agent access
  in the active session, which the Windows service launches automatically;
  otherwise, and for unattended sessions, those states return `not_available`.
  Real Windows verification is still open. Never capture or control them in a
  way that weakens Windows security.

### Idle-frame skip

- Compute a cheap 64×36 grayscale signature from the captured BGRA buffer
  before JPEG encoding; track the composited cursor position separately.
- If neither the signature nor the cursor position changed, skip encode and
  send. Drop capture cadence to 2 fps after 1 s idle, then 1 fps after 10 s.
- If only the cursor moved, send frames at a capped 10 fps for 0.5 s so the
  pointer stays smooth during control, then fall back to the idle cadence.
- If a small area changed (< 1% of the signature grid — a caret, a clock
  digit), send one frame at the idle cadence; do not restore the target fps.
- If a larger area changed (≥ 1%), send immediately and restore the requested
  fps for 2 s.
- Keep the existing ack-lag adaptation; idle frames do not advance `last_sent`,
  so quality can recover while idle.
- No protocol change; clients keep the last frame and show "idle" in stats
  when no frame arrives for > 1 s.

### Quality presets

| Preset | fps | quality | scale |
|---|---|---|---|
| Smooth | 10 | 40 | 0.4 |
| Balanced (default) | 15 | 60 | 0.5 |
| Sharp | 20 | 80 | 0.75 |
| Custom | sliders | sliders | sliders |

Presets are persisted per device and sent as `screen_update`. Changing a
preset resets the server adaptation target (existing behaviour). Keep the
protocol ranges: fps 1–30, quality 10–100, scale 0.1–1.0.

### Lifecycle

- **Fullscreen:** immersive mode + landscape lock in Flutter
  (`SystemChrome`), Fullscreen API + `screen.orientation.lock` where available
  on web. Restore orientation/UI on exit.
- **Wake lock:** `wakelock_plus` in Flutter; Screen Wake Lock API on web with
  a no-op fallback. Release on stop, background, or error.
- **Background:** stop streaming on `AppLifecycleState.paused`, resume on
  `resumed` if it was active. Web uses the Page Visibility API.
- **Reconnect:** remember the last `screen_start` settings; if streaming was
  active when the socket dropped, re-send `screen_start` after `hello_ok`.
  Do not auto-start if the user stopped it manually.
- **Stats overlay:** client-side fps, kbps, RTT, resolution, dropped frames;
  "idle" when frames are intentionally skipped.

### Performance pass

- Downscale with `Image.Resampling.BOX` for scale ≤ 0.5 (better than BILINEAR
  for large reductions), `subsampling=2` (4:2:0) for JPEG, `optimize=False`.
- Reuse the capture/encode buffer where possible; keep one worker thread.
- Update `docs/PERF.md` with idle, static-desktop, scrolling-video and Sharp
  preset numbers. Target: static desktop < 5% of one core (M7 streaming
  measured ~49%), streaming total PC CPU < 25%.

## 4. Settings

Add to `AppSettings` (Flutter) and `localStorage` (web):

| Key | Default | Range |
|---|---|---|
| `scrollRailSpeed` | 1.0 | 0.5–2.0 |
| `scrollRailInertia` | true | bool |
| `scrollRailVisible` | true | bool |
| `screenPreset` | `balanced` | `smooth|balanced|sharp|custom` |
| `screenFps` / `screenQuality` / `screenScale` | preset values | protocol ranges |
| `screenPrecisionLoupe` | false | bool |
| `screenShowStats` | false | bool |

Server config: `screen_capture_cursor` (default true).

## 5. Files likely to change

| Area | Files |
|---|---|
| Protocol | `docs/PROTOCOL.md`, `server/src/pocketdesk/protocol/messages.py`, `codec.py`, `server/tests/test_protocol.py` |
| Server input | `transport/ws_server.py`, `input/base.py` (release hook), `tests/test_ws.py` |
| Server screen | `screen/capture.py`, `screen/streamer.py`, `config.py`, `tests/test_screen.py`, `tests/test_config.py` |
| Flutter touchpad | `features/touchpad/touchpad_screen.dart`, new `scroll_rail.dart`, `test/scroll_rail_test.dart` |
| Flutter screen | `features/screen/screen_screen.dart`, new widgets/controllers, `core/models.dart`, `state/settings.dart`, `features/settings/settings_screen.dart`, `pubspec.yaml` (`wakelock_plus`) |
| Web | `server/web/touchpad.js`, `screen.js`, `index.html`, `style.css` |
| Docs | `FEATURES.md`, `ROADMAP.md`, `USER_GUIDE.md`, `PERF.md`, screenshots |

## 6. Test plan

**Unit / widget**

- `ScrollRailController`: accumulation, direction, fling decay, stop, clamp,
  no `move` messages.
- `pointer_abs`: model validation, codec, monitor-rect mapping, down/move/up
  pairing, release on stop/disconnect, forbidden when not streaming.
- Idle detector: unchanged frame skipped, small change threshold, cadence
  restore.
- Cursor compositor: coordinate math with a fake cursor image; skip on
  non-Windows.
- Flutter gesture controller: tap vs drag vs long-press, mode switch, zoomed
  coordinate mapping; widget tests for rail hit zone/semantics and toolbar.

**Integration / manual**

- Drag a window across the desktop from the phone; verify no stuck button
  after `screen_stop`, monitor change, and Wi-Fi drop.
- Rail: 10 s continuous drag + fling in Chrome, Notepad and a PDF; no cursor
  movement, no `rate_limited`.
- 30-minute stream soak: memory stable, no frame backlog, wake lock released
  on stop.
- Multi-monitor switch while dragging; tap accuracy within 5 px at 2× zoom.
- Background/foreground and reconnect auto-resume; user-stopped stream does
  not auto-start.
- `pytest`, `ruff check .`, `mypy src`, `flutter analyze`, `flutter test`.

**Security**

- `pointer_abs` only while streaming; strict 0–1 ranges; no new injection
  primitive beyond mouse buttons; release on every exit path; pointer bucket
  enforced; stats/logs never contain tokens or typed text.

## 7. Risks and open decisions

1. **Rail vs true scrollbar:** relative rail is honest but some users expect
   the thumb to stay where dragged. If a true scrollbar is required, the PC
   must expose per-app scroll position, which is not available generically.
2. **Gesture conflicts:** the explicit Control/View switch avoids hidden
   double-tap semantics. If it feels heavy, test a "one-finger drag pans only
   when zoomed" variant on device before committing.
3. **`pointer_abs` is a new input surface:** keep validation and release
   semantics strict; add it to the security test matrix.
4. **Cursor compositing:** DPI scaling and multi-monitor negative coordinates
   are the likely bugs; test at 100%/125%/150% and with a monitor left of the
   primary.
5. **Idle detection:** video, blinking cursors and clocks defeat naive hashes.
   Tune the threshold on real content; keep the 1 fps idle cadence as the
   fallback so the stream never appears dead.
6. **Web wake lock/orientation:** both require fullscreen/secure context and
   differ by browser; treat as progressive enhancement, never a hard failure.
7. **Battery:** PiP preview and fullscreen streaming are the biggest drains;
   measure before shipping the stretch items.

## 8. Suggested order

1. Protocol + server `pointer_abs` + tests.
2. Flutter scroll rail + tests; web parity.
3. Flutter screen gestures + toolbar; web parity.
4. Cursor, idle skip, presets; performance pass and `PERF.md`.
5. Fullscreen, wake lock, background pause, auto-resume, stats.
6. Docs, screenshots, physical-device QA, 30-minute soak.
