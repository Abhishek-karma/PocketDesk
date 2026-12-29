# Architecture

> This document describes the current v1 architecture: a LAN-only phone remote
> with one Flutter Android client and one Windows server running as a
> normal-user tray app. Requirements are in [`REQUIREMENTS.md`](REQUIREMENTS.md);
> the browser client, internet relay, unattended access and service/agent split
> were removed from v1 (preserved on the `archive/remote-features` branch).

## Components
1. **Server (PC)** — Python. One TLS port serves the pairing endpoint and the
   WebSocket; authenticates clients (v1 bearer token or v2 device key),
   injects input, captures the screen, verifies file uploads, and shows the QR
   and device state in the tray/GUI.
2. **Client (phone)** — Flutter Android app implementing the same protocol with
   strict certificate and server-identity fingerprint pinning and secure key
   storage.

## Tech stack (fixed — do not change without asking)
| Area | Choice |
|---|---|
| Server language | Python 3.11+ |
| Networking | `aiohttp` for **both** HTTPS (`/pair`) and WSS (`/ws`) on one port; `zeroconf` for mDNS |
| Input injection | `pynput` for mouse/keyboard |
| Screen capture | `mss` + `Pillow` (JPEG encode) |
| Models/validation | `pydantic` v2 |
| TLS | self-signed cert generated with `cryptography`, fingerprint pinned via QR; v2 server identity Ed25519 key |
| Server UI | Tray icon (`pystray`) + native status GUI + console fallback; QR via `qrcode` |
| Packaging | `PyInstaller` (single exe) + Inno Setup installer |
| Mobile | Flutter 3.x, Riverpod, `web_socket_channel`, `mobile_scanner` (QR), `flutter_secure_storage`, `nsd` (mDNS), `file_picker`, `shared_preferences`, `crypto`, `cryptography` |
| Tests | `pytest`, `pytest-asyncio`; `flutter_test` |

> Decision: a single `aiohttp` port replaces the earlier split between
> `websockets` and `aiohttp`. The `websockets` library is intentionally **not**
> a dependency. See `PROTOCOL.md` §1.

## Folder layout
```
pocketdesk/
├── AGENTS.md
├── README.md
├── docs/
│   ├── REQUIREMENTS.md  # v1 LAN requirements and acceptance criteria
│   ├── ARCHITECTURE.md
│   ├── PROTOCOL.md      # v1 wire protocol (source of truth for v1)
│   ├── PROTOCOL-V2.md   # v2 LAN device keys, sessions, permissions
│   ├── SECURITY.md
│   ├── THREAT-MODEL.md
│   ├── FEATURES.md
│   ├── ROADMAP.md
│   ├── TESTING.md
│   ├── PACKAGING.md
│   ├── USER_GUIDE.md
│   ├── M8-PLAN.md
│   ├── QA-BUG-TRACKER.md
│   ├── PERF.md
│   ├── V1-REGRESSION.md
│   ├── RELEASE-CHECKLIST.md # release gates & physical-device test matrix
│   ├── WINDOWS-RECOVERY.md  # install, helper, recovery & uninstall guide
│   ├── adr/             # ADR-0001, 0004, 0006, 0007, 0008, 0009, 0010
│   └── screenshots/
├── .github/workflows/ci.yml, release.yml
├── packaging/           # PyInstaller spec, icon, Inno Setup, helper_install/remove.ps1, smoke_exe.py
├── server/
│   ├── pyproject.toml
│   ├── tools/perf_pass.py
│   ├── tests/
│   └── src/pocketdesk/
│       ├── __main__.py          # entry point: normal-user tray app + pywebview main thread
│       ├── config.py            # settings, paths, ports, logging
│       ├── app.py               # wires everything together
│       ├── app_runtime.py       # lifecycle, pairing code, pause/resume, tray actions
│       ├── identity.py          # v2 server identity key + signature verify
│       ├── fs_security.py       # owner-only file permissions (0600 / Windows ACL)
│       ├── network.py           # private address discovery/filtering
│       ├── clock.py             # injectable clock
│       ├── desktop.py           # Windows desktop state detection (active/locked/sign_in/uac/secure/none)
│       ├── secure_desktop.py    # LocalSystem check + InputDesktopAttachment
│       ├── secure_dir.py        # reparse-point + owner check for protected dirs
│       ├── agent_launch.py      # active console session worker launcher/supervisor
│       ├── helper_protocol.py   # length-prefixed helper IPC Pydantic models
│       ├── helper_pipe.py       # Windows named-pipe transport (\\.\pipe\PocketDeskHelper)
│       ├── helper_client.py     # tray-side named-pipe client
│       ├── helper_service.py    # optional zero-network LocalSystem service wrapper
│       ├── helper_worker.py     # console-session worker (TokenUIAccess = 1)
│       ├── helper_capture.py    # 0x01FF capture thread (mss + JPEG)
│       ├── helper_input.py      # 0x01FF SendInput thread
│       ├── transport/
│       │   ├── ws_server.py     # WSS server composition
│       │   ├── ws_server_core.py, ws_server_common.py, ws_server_auth.py,
│       │   │   ws_server_dispatch.py, ws_server_handle.py
│       │   ├── session.py       # per-connection session and live registry
│       │   ├── input_handler.py # pointer, keyboard, media, clipboard and system input
│       │   ├── clipboard_watcher.py # opt-in foreground clipboard change watcher
│       │   ├── screen_handler.py # screen stream lifecycle and pointer mapping
│       │   ├── file_handler.py  # file upload and binary chunk handling
│       │   ├── http_server.py   # minimal GET / notice and POST /pair
│       │   ├── rate_limit.py    # per-bucket token buckets
│       │   └── discovery.py     # mDNS advertise
│       ├── auth/
│       │   ├── pairing.py       # code creation, QR payload, per-flow codes, lockout
│       │   ├── devices.py       # device records, tokens.json migration, revoke
│       │   ├── devices_runtime.py # trust/permission helpers over the store
│       │   ├── tokens.py        # v1 token API view over the device store
│       │   ├── tls.py           # self-signed cert + fingerprint
│       │   └── audit.py         # local JSON-lines audit log (no secrets)
│       ├── protocol/
│       │   ├── messages.py      # public message model and parser exports
│       │   ├── base.py          # constants and shared validation helpers
│       │   ├── client_messages.py # client-to-server models and parser
│       │   ├── server_messages.py # server-to-client models
│       │   └── codec.py         # parse/serialize, binary frame header
│       ├── input/
│       │   ├── base.py          # injector interfaces + fakes for tests
│       │   ├── mouse.py, keyboard.py, media.py, clipboard.py
│       │   ├── desktop_router.py # routes secure desktops through PocketDeskHelper
│       │   ├── coalesce.py      # ~8 ms move accumulator
│       │   ├── factory.py       # builds real injectors (Windows-only)
│       │   ├── arbiter.py       # per-session input ownership/held state
│       │   └── hotkeys.py       # panic global hotkey
│       ├── screen/
│       │   ├── capture.py       # mss capture + helper routing
│       │   ├── cursor.py, cursor_types.py, cursor_render.py
│       │   ├── idle.py          # static-frame skip + idle cadence
│       │   └── streamer.py      # frame loop, adaptive quality
│       ├── files/
│       │   ├── transfer.py          # sanitizing, hashing, size limits, service
│       │   └── transfer_runtime.py  # quotas, credit flow control, expiry
│       └── ui/
│           ├── tray.py, tray_runtime.py  # tray icon, devices menu, notifications
│           ├── gui.py, gui_api.py, window.py # pywebview/WebView2 desktop window + bridge
│           ├── web/             # local index.html, app.js, app.css, theme.css (strict CSP)
│           ├── qr.py, icon.py, status.py
└── mobile/                      # Flutter app
    ├── lib/
    │   ├── core/                # client, pairing, pinning, device_key, clipboard_sync,
    │   │                        # friendly_errors, custom_shortcuts, share_target, theme, uploader
    │   ├── features/            # connect, home, touchpad (+controls/guide/rail), keyboard (+clipboard_bar),
    │   │                        # screen, media, files, settings
    │   ├── state/               # Riverpod connection/settings/share_inbox controllers
    │   └── main.dart
    ├── test/                    # protocol, pinning, QR, pairing, clipboard, onboarding, layout, widget tests
    └── tool/smoke_client.dart   # live core pairing/client smoke
```

## Endpoints (all on the one TLS port, default 8765)
| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/` | none | Minimal notice (the app is required; no web client) |
| `POST` | `/pair` | one-time code | Issue a device/v2 pairing result (legacy token + optional `public_key` upgrade) |
| `GET` | `/ws` | device token or device key in handshake | WebSocket upgrade (v1 `hello` or v2 `challenge`/`hello_v2`) |

mDNS advertises `_pocketdesk._tcp` with TXT `name=<server name>`, `v=1`, `port=<port>`. **Never** put codes, tokens or fingerprints in mDNS TXT records.

## Data flow
1. Server starts → loads/creates cert + server identity → starts the single `aiohttp` TLS site → advertises mDNS → shows QR (`https://<ip>:8765/?code=<one-time-code>&fp=<cert-fingerprint>`).
2. App scans QR (or manual entry) → verifies the certificate fingerprint → pairs:
   - QR: `POST /pair` with `code` + `public_key` → response carries the v1 token plus v2 `device_id`/`fingerprint`; the app discards the token and connects with `hello_v2`.
   - Manual: v2 `pair_request` over WSS (per-flow tray code) with fallback to `/pair` only if the server lacks v2.
3. App opens `wss://<ip>:8765/ws` and authenticates with `hello_v2` (device-key signature over the server nonce) or v1 `hello` (legacy token) within 5 s → server replies `hello_ok` with `caps` and (v2) `permissions`.
4. Client sends input events; server validates against pydantic models, checks v2 permissions and injects via interfaces. If screen view is on, server pushes `0x01` binary JPEG frames; file uploads arrive as `0x02` chunks.
5. Ping/pong carries `n` as a millisecond timestamp so the client can display RTT.

## Concurrency model
- One `asyncio` loop. Blocking work (screen capture, JPEG encode, file hashing/writes, token/config saves) runs in `run_in_executor`/worker threads.
- Per-connection session holds auth state, rate-limit buckets, active feature state and transfer state.
- Coalesce `move` events: apply the latest accumulated delta every ~8 ms tick.
- Injectors sit behind `input/base.py` interfaces (`MouseInjector`, `KeyboardInjector`, `MediaInjector`) so tests use fakes and never move a real cursor.

## Configuration (server, `config.py`; defaults)
| Key | Default | Notes |
|---|---|---|
| `bind_address` | `0.0.0.0` | Source-IP filtering always applied (`SECURITY.md` §6) |
| `port` | `8765` | Single HTTPS + WSS port |
| `config_dir` | OS user config dir | Holds cert, server identity key, device store, settings, logs |
| `server_name` | machine hostname | Shown in `hello_ok` and mDNS |
| `pairing_code_ttl_s` | `120` | |
| `max_pair_attempts` | `5` | Per code |
| `ip_lockout_minutes` | `5` | |
| `pairing_global_rate_per_min` | `20` | |
| `max_file_size_bytes` | `2147483648` | 2 GiB |
| `per_device_quota_bytes` | `10 GiB` | Counts existing files per device |
| `total_quota_bytes` | `100 GiB` | Counts all files in `Received/` |
| `free_disk_floor_bytes` | `5 GiB` | Reject uploads that would drop below this |
| `file_credit_window_bytes` | `262144` | v2 credit-mode window |
| `allow_executables` | `false` | Blocked extension list in `SECURITY.md` §8 |
| `allow_system_actions` | `false` | Gates `system` cap |
| `single_controller` | `false` | v2 input ownership flag; off keeps v1 multi-client input |
| `max_concurrent_transfers` | `2` | |
| `file_transfer_idle_timeout_s` | `300` | Idle uploads are discarded and quota is released; minimum 1, cannot be disabled |
| `panic_hotkey` | `ctrl+alt+shift+p` | |
| `screen_capture_cursor` | `true` | Composite the cursor into frames (off = faster capture) |
| `log_level` | `INFO` | Never logs tokens/codes/keys/text |

Client settings (Flutter): `sensitivity` 1.0 (0.5–3), `scroll_speed` 1.0, `natural_scrolling` true, `haptics` true, `theme` system, plus scroll-rail and screen-preset settings. Screen `fps`/`quality`/`scale` are sent per `screen_start`/`screen_update`; the server does no scaling.

## Platform notes
Windows is the only v1 target. The server runs as a normal-user tray app and
is the only network listener. When the optional `PocketDeskHelper` service is
installed (`docs/adr/0009-secure-desktop-helper.md`), it runs as a
zero-network `LocalSystem` supervisor launching a console-session worker with
`TokenUIAccess = 1` that serves `\\.\pipe\PocketDeskHelper` using separate
`0x01FF`-attached capture and `SendInput` threads for lock/sign-in/UAC screens.
Without the helper, UAC prompts, the lock screen and the sign-in screen are not
controlled.
macOS and Linux server support is frozen out of the active roadmap; Linux is
used for development and tests with fake injectors.

- **Windows:** Unicode text via `SendInput(KEYEVENTF_UNICODE)`; cursor capture
  via Win32 cursor APIs.
- **macOS / Linux:** existing platform notes are retained for reference only;
  not shipped.
