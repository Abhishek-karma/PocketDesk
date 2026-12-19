# PocketDesk user guide

PocketDesk turns a phone into a touchpad, keyboard, screen viewer, media remote
and file drop for a Windows PC on the same local network. Nothing leaves the
LAN: the only network service is the PC's TLS port (default **8765**).

## Install and run

### Installer (recommended)

Run `PocketDesk-<version>-Setup.exe`. Windows asks for administrator approval to
install under `Program Files` and to add a **Private**-network firewall rule.
Optional tasks add a desktop shortcut and start PocketDesk with Windows.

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
| Idle | No paired devices |
| Waiting for device | At least one device token exists |
| Controlled by `<device>` | A client is connected |
| Screen shared with `<device>` | Streaming is active |
| PocketDesk paused | Connections are refused until resumed |

Right-click the tray icon for **Show pairing QR**, device revocation,
pause/resume, panic (disconnect all) and quit.

![Pairing screen](screenshots/connect.jpg)

## Pair a phone

1. Right-click the tray icon → **Show pairing QR**. The QR contains the PC
   address, port, a one-time 6-digit code and the certificate fingerprint.
2. **Flutter app:** open the Scan tab and point the camera at the QR. The app
   pins the fingerprint before requesting a token.
3. **Manual fallback:** if the camera cannot scan, open Manual and enter the PC
   address, port, 6-digit code and the full 64-character fingerprint.
4. **Phone browser:** open the QR's URL (the pairing code is carried in the
   link), compare the certificate fingerprint shown by the browser with the
   one on the PC, then tick "I verified this fingerprint".

![Manual pairing](screenshots/manual.png)

The code is single-use and expires after 120 seconds. Five wrong attempts lock
that device's IP for five minutes. The token is stored in the app's secure
storage and is remembered across launches.

## Controls

The Flutter app provides the full controls below (including the M8 scroll rail
and screen Control/View tools). The browser client covers pairing, touchpad,
keyboard, basic screen view/tap, media and file upload; the M8 scroll rail,
screen Control/View/Keys toolbar and landscape fullscreen are currently
Flutter-only.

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
  on the PC. Scroll up/down and Left/Middle/Right toolbar buttons work at the
  current PC cursor.
- **View:** pan and pinch the image locally without sending PC input.
- Toggle **Keys** to open a phone text field above a single scrollable row of
  quick keys (Esc, Tab, Enter, Bksp, arrows) and sticky Ctrl/Alt/Shift/Win.
  Tap the field to raise the phone keyboard; typed text is sent to the PC in
  order, and the row's keys stay in the same paced queue.
- Use the rotate button to switch to landscape fullscreen while sharing; the
  app bars, navigation bar and system bars hide until you rotate back or press
  Back.
- Pinch zooms locally; **fit screen** resets the zoom. Stop sharing when
  finished. Secure/UAC desktops cannot be captured or clicked by design.

### Media and presentations

![Media](screenshots/media.png)

Play/pause, previous/next, volume and mute use the PC's media keys.
Presentation buttons send Page Up/Down, F5, Esc or `B` (blank) to the focused
slideshow.

System actions (lock/sleep) appear only after **Allow system actions** is
enabled from the tray. It is off by default.

### Files

![Files](screenshots/files.png)

Choose one or more files, then Upload. Files appear in
`%USERPROFILE%\PocketDesk\Received\` with collision-safe names. The server checks
the declared size, streams to a temporary file and verifies SHA-256 before
renaming. Executables are rejected by default, and the server never overwrites
an existing file.

## Security and privacy

- The server only accepts private-network peers and never advertises itself
  beyond local interfaces.
- Every WebSocket requires a paired token; pairing requires the one-time code.
- The phone app pins the TLS certificate fingerprint. A changed certificate is
  rejected until you re-pair.
- Panic: `Ctrl+Alt+Shift+P` on the PC disconnects every client and pauses the
  server. The tray menu offers the same action.
- Revoke a device (or all devices) from the tray if a phone is lost.
- Logs live in `%APPDATA%\PocketDesk\logs\pocketdesk.log` (1 MB × 3) and never
  contain tokens, pairing codes or typed text.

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
- Test from the phone browser: `https://<pc-ip>:8765/` should show the PocketDesk
  landing page after accepting the self-signed certificate warning.

### "Certificate fingerprint mismatch"

The PC created a new certificate. This happens after the LAN IP changes (DHCP),
after deleting `%APPDATA%\PocketDesk\cert.pem`/`key.pem`, or after moving the
server to another PC. Old pins are intentionally rejected:
in the app, forget the server and scan the new QR; in the browser, clear the
saved token and verify the new fingerprint.

### Pairing code expired or already used

Click **Show pairing QR** again for a fresh code. A code can be used once. If
five attempts failed, wait five minutes for the IP lockout to clear.

### Screen view is black or slow

Windows secure desktops (UAC prompts, the login screen, some full-screen
protected video) cannot be captured. Capture cost is mostly JPEG encoding; on
a slow PC lower the requested `fps`, `quality` or `scale` (quality presets are
planned M8 work). On multi-monitor PCs, select the correct monitor.

### Keyboard or mouse does nothing

Windows blocks simulated input into elevated windows unless the server itself
runs elevated; that is a Windows integrity-level rule. Click the target window
first, make sure the phone shows "Connected", and check the tray state. System
lock/sleep actions stay hidden until explicitly enabled in the tray.

### File upload fails

- The default per-file limit is 2 GB and two transfers may run at once.
- `.exe`, `.bat`, `.cmd`, `.msi`, `.ps1`, `.scr` and similar executable
  extensions are rejected unless `allow_executables = true`.
- The server checks the declared size, streams to a temporary file and verifies
  SHA-256 before renaming. A failed transfer leaves no partial file; retry from
  the phone.
- Names with reserved device names or invalid Windows characters are sanitized.

### Start over / uninstall

To reset pairing and the certificate, quit PocketDesk, delete
`%APPDATA%\PocketDesk` (this removes tokens and the certificate), and start
again. Received files in `%USERPROFILE%\PocketDesk\Received` are separate and are
never deleted by the uninstaller.

Uninstalling removes the program, shortcuts, startup entry and firewall rule.
It intentionally keeps settings, tokens, logs and received files.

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
