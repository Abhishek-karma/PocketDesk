# PocketDesk user guide

PocketDesk turns a phone into a touchpad, keyboard, screen viewer, media remote
and file drop for a Windows PC on the same local network. It is a LAN-only
remote: there is no internet relay, no unattended access and no browser client.

**Supported PC:** Windows 10 and Windows 11 (x64). **Supported phone:** Android
7.0+ with the Flutter app. iOS is not supported.

## Install and run

### Installer (recommended)

Run `PocketDesk-<version>-Setup.exe`. Windows asks for administrator approval to
install under `Program Files` and to add a **Private**-network firewall rule.
Optional tasks add a desktop shortcut and start PocketDesk with Windows.
PocketDesk runs as a normal-user tray app; it does not install a Windows
service or a LocalSystem agent.

The installer is not code-signed yet, so SmartScreen may say "unknown
publisher". Choose **More info → Run anyway** only if you obtained the installer
from a source you trust.

### Portable EXE

Run `PocketDesk.exe`. There is no console window: PocketDesk lives in the
notification area. The first launch triggers the standard Windows Firewall
prompt; allow access on **Private networks** only.

### First look

The tray icon shows state by colour and tooltip:

| State | Meaning |
|---|---|
| PocketDesk running (no device) | No paired devices |
| Waiting for device | At least one device exists |
| Controlled by `<device>` | A client is connected |
| Presenting: `<device>` | A client started a presentation |
| Screen shared with `<device>` | Streaming is active |
| PocketDesk paused | Connections are refused until resumed |

Right-click the tray icon for **Show pairing QR**, **Show pairing code**,
device revocation, per-device permissions, pause/resume, panic (disconnect all)
and quit.

![Pairing screen](screenshots/connect.jpg)

## Pair a phone

1. Right-click the tray icon → **Show pairing QR** (or **Show pairing code** for
   the manual flow). The QR contains the PC address, port, a one-time 6-digit
   code and the certificate fingerprint.
2. **Flutter app:** open the Scan tab and point the camera at the QR. The app
   pins the certificate and server identity fingerprints before pairing.
3. **Manual fallback:** if the camera cannot scan, open Manual and enter the PC
   address, port, 6-digit code and the full 64-character fingerprint. The
   **Show pairing code** tray action creates a fresh code for this flow.

![Manual pairing](screenshots/manual.png)

The code is single-use and expires after 120 seconds. Five wrong attempts lock
that device's IP for five minutes. The device key is stored in the app's secure
storage and is remembered across launches, so reconnects need no re-pairing.

## Controls

### Touchpad

![Touchpad](screenshots/touchpad.png)

- One finger drag moves the pointer; tap clicks; double-tap double-clicks.
- Touch and hold, then drag, holds the left button down.
- Two fingers scroll; a two-finger tap is a right click; pinch zooms.
- Drag the vertical **scroll rail** on the right edge to scroll precisely; it
  never moves the PC cursor. A quick flick adds decaying momentum.
- Left/Middle/Right buttons click without tapping the pad.
- Sensitivity, scroll speed, natural scrolling and haptics are in Settings.

### Keyboard

![Keyboard](screenshots/keyboard.png)

Type with the phone keyboard; PocketDesk sends text to the focused PC window.
Special keys, sticky Ctrl/Alt/Shift/Win, shortcuts (Copy, Paste, Undo, Alt+Tab,
Win+D) and F1–F12 are available below the text field. Backspace, Enter, arrows
and shortcuts are sent as key events.

### Screen view

![Screen view](screenshots/screen.png)

Open Screen → **Share screen**. Choose a monitor and a **Control** or **View**
mode:

- **Control:** tap = left click, long-press = right click, drag = press and drag
  on the PC, two-finger drag = scroll, two-finger tap = right click. Scroll
  up/down (hold to repeat) and Left/Middle/Right toolbar buttons work at the
  current PC cursor.
- **View:** pan and pinch the image locally without sending PC input. `Fit`
  resets the transform.
- **Quality presets:** Smooth (10 fps / 40 / 0.4), Balanced (15 / 60 / 0.5,
  default), Sharp (20 / 80 / 0.75), or Custom sliders. The choice is saved for
  this paired PC and sent as `screen_update`.
- **Precision loupe:** toggle the 2× magnifier and crosshair; taps and drags
  land at the crosshair above the finger. Haptic feedback confirms a press.
- **Statistics:** toggle the overlay for client fps, kbps, RTT, resolution,
  dropped frames and `idle` when frames stop changing.
- Toggle **Keys** to open a phone text field above a single scrollable row of
  quick keys (Esc, Tab, Enter, Bksp, arrows) and sticky Ctrl/Alt/Shift/Win.
  Tap the field to raise the phone keyboard; typed text is sent to the PC in
  order, and the row's keys stay in the same paced queue.
- Use the rotate button for landscape fullscreen while sharing; app bars,
  navigation bar and system bars hide until you rotate back or press Back.
- **Wake lock:** the screen stays awake while streaming and is released on
  stop, background, disconnect or error.
- **Background and reconnect:** streaming pauses when the app goes to the
  background and resumes on return if it was active. After a Wi-Fi drop it
  resumes automatically after reconnect only if it was active; a manual stop
  stays stopped.
- Pinch zooms locally; **fit screen** resets the zoom. Stop sharing when
  finished. UAC prompts, the lock screen and the sign-in screen are not
  controlled; PocketDesk never weakens or bypasses Windows security.

### Media and presentations

![Media](screenshots/media.png)

Play/pause, previous/next, volume and mute use the PC's media keys.
Presentation buttons send Page Up/Down, F5, Esc or `B` (blank) to the focused
slideshow.

System actions (lock/sleep) appear only after **Allow system actions** is
enabled from the tray. It is off by default.

**System audio** (when the PC advertises `audio`): tap **Start audio** to hear
the PC's playback on the phone; use **Mute audio** to silence the phone without
stopping the stream, and **Stop audio** to end it. Streaming is off by default.
New key-paired phones receive the `audio.listen` permission by default; for
existing phones enable `audio.listen` under **Devices** on the PC (the phone
shows a permission hint otherwise). Only PC playback is captured — never the
microphone.

### Files

![Files](screenshots/files.png)

Choose one or more files, then Upload. Files appear in
`%USERPROFILE%\PocketDesk\Received\` with collision-safe names. The server checks
the declared size, streams to a temporary file and verifies SHA-256 before
renaming. Executables and scripts are rejected by default, and the server never
overwrites an existing file.

Settings such as rail speed, inertia, visibility, screen preset/custom values,
loupe and statistics are saved per paired PC in the app.

## Security and privacy

- The server only accepts private-network peers and never advertises itself
  beyond local interfaces.
- Every WebSocket requires a paired device; pairing requires the one-time code.
- The app pins the TLS certificate and server identity fingerprints. A changed
  certificate or server identity is rejected until you re-pair.
- Panic: `Ctrl+Alt+Shift+P` on the PC disconnects every client and pauses the
  server. The tray menu offers the same action.
- Revoke a device (or all devices) from the tray if a phone is lost.
- Logs live in `%APPDATA%\PocketDesk\logs\pocketdesk.log` (1 MB × 3) and never
  contain tokens, pairing codes, keys or typed text.

## Troubleshooting

### The phone cannot reach the PC

- Both devices must be on the same non-guest Wi-Fi. Guest networks and some
  routers enable client/AP isolation, which blocks PC-to-phone connections.
- A VPN on either device can route traffic away from the LAN; turn it off while
  pairing, or configure the VPN for local-network access.
- Allow PocketDesk on **Private** networks in Windows Firewall. If the prompt was
  dismissed, run this in an elevated Command Prompt (adjust the path for the
  portable EXE):

  ```bat
  netsh advfirewall firewall add rule name="PocketDesk Server" dir=in ^
    action=allow program="C:\Program Files\PocketDesk\PocketDesk.exe" ^
    protocol=TCP localport=8765 profile=private enable=yes
  ```

  The stock installer adds an equivalent rule named
  `PocketDesk Server (installed)` for you and removes it on uninstall. If you
  change `port` in `config.toml`, update the rule as well.
- From a phone browser, `https://<pc-ip>:8765/` should respond over TLS with a
  notice that the Android app is required (there is no browser client).

### "Certificate fingerprint mismatch"

The PC created a new certificate. This happens after the LAN IP changes (DHCP),
after deleting `%APPDATA%\PocketDesk\cert.pem`/`key.pem`, or after moving the
server to another PC. Old pins are intentionally rejected: in the app, forget
the server and scan the new QR.

### Pairing code expired or already used

Click **Show pairing QR** again for a fresh code. A code can be used once. If
five attempts failed, wait five minutes for the IP lockout to clear.

### Screen view is black or slow

UAC prompts, the lock screen and the sign-in screen are not controlled — the
server runs as a normal-user tray app. Capture cost is mostly JPEG encoding; on
a slow PC lower the requested `fps`, `quality` or `scale` or choose the Smooth
preset. On multi-monitor PCs, select the correct monitor.

### Keyboard or mouse does nothing

Windows blocks simulated input into elevated windows unless the server itself
runs elevated; that is a Windows integrity-level rule. Click the target window
first, make sure the phone shows "Connected", and check the tray state. System
lock/sleep actions stay hidden until explicitly enabled in the tray.

### File upload fails

- The default per-file limit is 2 GB and two transfers may run at once.
- `.exe`, `.bat`, `.cmd`, `.ps1`, `.msi`, `.scr`, `.vbs`, `.js`, `.hta`,
  `.lnk`, `.jar`, `.reg`, `.com` and similar executable/script extensions are
  rejected unless `allow_executables = true`.
- The server checks the declared size, streams to a temporary file and verifies
  SHA-256 before renaming. A failed transfer leaves no partial file; retry from
  the phone.
- Names with reserved device names or invalid Windows characters are sanitized.

### Start over / uninstall

To reset pairing and the certificate, quit PocketDesk, delete
`%APPDATA%\PocketDesk` (this removes device records and the certificate), and
start again. Received files in `%USERPROFILE%\PocketDesk\Received` are separate
and are never deleted by the uninstaller.

Uninstalling removes the program, shortcuts, startup entry and firewall rule.
It intentionally keeps settings, device records, logs and received files. There
is no auto-update; run a newer installer to upgrade and keep the user data.

## Configuration

Settings live in `%APPDATA%\PocketDesk\config.toml`; `POCKETDESK_*` environment
variables override them. Common values:

```toml
port = 8765
server_name = "My PC"
bind_address = "0.0.0.0"
allow_system_actions = false
allow_executables = false
max_file_size_bytes = 2147483648
panic_hotkey = "ctrl+alt+shift+p"
log_level = "INFO"
```

Port, name and log-level changes require a restart. Firewall rules must match a
changed port.

## Known limitations

- Windows-only server; iOS is not supported.
- The EXE and installer are unsigned until a Windows code-signing certificate
  is purchased.
- Internet relay and unattended access are not part of v1.
- UAC prompts, the lock screen and the sign-in screen are not controlled.
- Uploaded files are not virus-scanned and are never auto-opened.
- No clipboard sync, PC-to-phone transfer, gamepad or resumable file
  transfers.
- System audio requires the Opus runtime and a Windows WASAPI playback device;
  when unavailable the System audio section is hidden and the feature is
  disabled. (No microphone capture is supported.)
- The project licence has not been selected by the owner.
