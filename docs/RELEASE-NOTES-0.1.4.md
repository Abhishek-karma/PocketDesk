# PocketDesk v0.1.4 — Multi-device UI, real names, updater, notifications, keyboard & touchpad upgrades

PocketDesk v0.1.4 improves multi-device management, replaces generic phone
names with real Android device names (plus PC-side renaming), adds an opt-in
SHA-256 verified updater, introduces local Android notifications, and delivers
major keyboard and touchpad ergonomics upgrades.

## Highlights

- **Multi-device management & clearer reconnect errors:**
  - Windows **Home** now lists all connected phones with individual
    **Disconnect** buttons instead of showing only the most recently active one.
  - Tray/window status labels append ` (+N)` when multiple phones are connected.
  - Android `onFatal` no longer forces `code: 'unsupported'`, so `4403`
    (`device key required`) and `4426` (`server identity key changed`) surface
    their real reason and next action (`Pair again`).
  - Added automated multi-device concurrent reconnect tests (QR + QR, QR + manual
    code, rename persistence).
- **Real device names & PC-side rename:**
  - Android reads `Settings.Global` `"device_name"` (falling back to
    `Build.MANUFACTURER` + `Build.MODEL`) via a native MethodChannel with no new
    dependencies and pre-fills the pairing name fields.
  - Windows **Devices** adds an inline **Rename** editor (no `window.prompt`),
    updating both live sessions and `devices.json` atomically with audit logging.
- **Opt-in, user-triggered updater (GitHub Releases + SHA-256):**
  - Explicit **Check for updates** button in Settings on both Windows and Android
    (no background phone-home, no telemetry).
  - Enforces HTTPS, strict GitHub host/redirect allowlisting, strict semver
    comparison, size caps, and mandatory `SHA256SUMS.txt` verification on Windows
    before launching the installer or revealing the portable EXE.
- **Android local notifications:**
  - Dependency-free Android `NotificationManager` channels for silent connection
    status (`pocketdesk_connection`) and user-triggered update alerts
    (`pocketdesk_updates`), controlled by a **Show notifications** toggle in
    Settings (`POST_NOTIFICATIONS` on Android 13+).
- **Keyboard upgrades (zero protocol changes):**
  - Pinned Termux-style key bar above the soft keyboard with `Esc`, `Tab`,
    modifiers, arrows, `Bksp`, `Enter`, and `Space`, plus long-press auto-repeat
    (`85 ms`, under the 20/s rate limit) and haptics.
  - Sticky modifiers now intercept soft-keyboard ASCII letters/digits, double-tap
    or long-press locks modifiers with a **Release all** bar, and **Switch app**
    enters live `Alt+Tab` mode (releasing `Alt` on **Done**, disconnect,
    background, or dispose).
  - Added **Private** (password) typing mode, **Clear field**, multi-line input,
    and presets (`Cut`, `Select all`, `Redo`, `Find`, `Close tab`, `Task Mgr`).
  - Server normalizes `\r\n` → `\n` (skipping bare `\r`) and uses
    layout-independent Windows virtual-key codes (`VK_A`–`VK_Z`, `VK_0`–`VK_9`)
    for hotkeys on Windows.
- **Touchpad upgrades (zero protocol changes):**
  - Fractional 2-axis scroll accumulator (`pixelsPerStep = 14.0`) with
    consistent natural scrolling on both axes and fling momentum.
  - Cumulative displacement lock for 2-finger scroll vs. pinch-zoom (prevents
    horizontal scrolling or finger lag from triggering zoom).
  - Explicit double-tap → `click(n: 2)`, **Drag lock** chip (placed outside the
    pointer `Listener` so toggling never fires a stray click), palm rejection
    during active drag, and background drag release.
  - 3-finger tap (middle click) and 3-finger swipes (`Win+Tab`, `Win+D`,
    `Alt+Tab`, `Alt+Shift+Tab`).
  - Settings toggles for **Pointer acceleration** (default on) and **Scroll rail
    on left** (default off).

## Notes

- **Verified by CI:** Linux `server` (`ruff`, `mypy`, `pytest`, `pip-audit`),
  `server-windows` (`pytest` on Windows), `windows-package` (`PocketDesk.exe`
  + `PocketDesk-0.1.4-Setup.exe` + checksums), `mobile` (`flutter analyze`,
  `flutter test`, debug APK), and `android-release-verify` (signed release APK).
- **Still unverified on physical hardware:** live Windows 10/11 WebView2 inline
  rename, alternate-layout VK hotkeys, live updater download/launch against GitHub
  Releases, Android 13+ notification prompt/shade, real multi-touch acceleration
  and 3-finger gestures, and clean install/upgrade/uninstall.
- **Known limits:** Windows EXEs are not yet Authenticode-signed (SmartScreen
  warning). `PocketDeskHelper` remains opt-in via PowerShell scripts.
