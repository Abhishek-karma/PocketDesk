# Architecture

> This document describes the current v1 LAN implementation. For the target
> LAN + internet architecture, module boundaries, migration plan and
> acceptance criteria, see [`ARCHITECTURE-REMOTE.md`](ARCHITECTURE-REMOTE.md).
> For the audit behind it, see [`AUDIT.md`](AUDIT.md).

## Components
1. **Server (PC)** — Python. One TLS port serves the web client, pairing endpoint and WebSocket; authenticates clients, injects input, captures the screen, and shows the QR in the tray/console.
2. **Client (phone)** — Phase A: web client (HTML/JS) served by the server. Phase B: Flutter app (Android + iOS) implementing the same protocol with strict fingerprint pinning and secure token storage.

## Tech stack (fixed — do not change without asking)
| Area | Choice |
|---|---|
| Server language | Python 3.11+ |
| Networking | `aiohttp` for **both** HTTPS (web client + `/pair`) and WSS (`/ws`) on one port; `zeroconf` for mDNS |
| Input injection | `pynput` for mouse/keyboard |
| Screen capture | `mss` + `Pillow` (JPEG encode) |
| Models/validation | `pydantic` v2 |
| TLS | self-signed cert generated with `cryptography`, fingerprint pinned via QR |
| Server UI | Tray icon (`pystray`) + console fallback; QR via `qrcode` |
| Packaging | `PyInstaller` (single exe) |
| Mobile | Flutter 3.x, Riverpod, `web_socket_channel`, `mobile_scanner` (QR), `flutter_secure_storage`, `nsd` (mDNS), `file_picker`, `shared_preferences`, `crypto` |
| Tests | `pytest`, `pytest-asyncio`; `flutter_test` |

> Decision: a single `aiohttp` port replaces the earlier split between `websockets` and `aiohttp`. The `websockets` library is intentionally **not** a dependency. See `PROTOCOL.md` §1.

## Folder layout
```
pocketdesk/
├── AGENTS.md
├── README.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── PROTOCOL.md
│   ├── SECURITY.md
│   ├── FEATURES.md
│   ├── ROADMAP.md
│   ├── TESTING.md
│   ├── PACKAGING.md     # Windows EXE/installer build + release checks
│   ├── USER_GUIDE.md    # install, pairing, controls, troubleshooting
│   └── PERF.md          # measured latency/CPU
├── .github/workflows/ci.yml
├── packaging/          # PyInstaller spec, icon, Inno Setup script, build.ps1
├── server/
│   ├── pyproject.toml
│   ├── web/
│   │   ├── index.html
│   │   ├── app.js
│   │   ├── protocol.js, touchpad.js, keyboard.js, screen.js, files.js, sha256.js
│   │   └── style.css
│   ├── tests/
│   └── src/pocketdesk/
│       ├── __main__.py          # entry point (python -m pocketdesk)
│       ├── config.py            # settings, paths, ports, logging
│       ├── app.py               # wires everything together
│       ├── fs_security.py       # owner-only file permissions (0600 / Windows ACL)
│       ├── transport/
│       │   ├── ws_server.py     # aiohttp WSS handler, auth gate and routing
│       │   ├── session.py       # per-connection session and live registry
│       │   ├── input_handler.py # pointer, keyboard, media and system input
│       │   ├── screen_handler.py # screen stream lifecycle and pointer mapping
│       │   ├── file_handler.py  # file upload and binary chunk handling
│       │   ├── http_server.py   # web client + POST /pair
│       │   ├── rate_limit.py    # per-bucket token buckets
│       │   └── discovery.py     # mDNS advertise
│       ├── auth/
│       │   ├── pairing.py       # code creation, QR payload, lockout
│       │   ├── devices.py       # device records, tokens.json migration, revoke
│       │   ├── tokens.py        # v1 token API view over the device store
│       │   └── tls.py           # self-signed cert + fingerprint
│       ├── protocol/
│       │   ├── messages.py      # public message model and parser exports
│       │   ├── base.py          # constants and shared validation helpers
│       │   ├── client_messages.py # client-to-server models and parser
│       │   ├── server_messages.py # server-to-client models
│       │   └── codec.py         # parse/serialize, binary frame header
│       ├── input/
│       │   ├── base.py          # injector interfaces + fakes for tests
│       │   ├── mouse.py
│       │   ├── keyboard.py      # key allowlist + Unicode typing
│       │   ├── media.py
│       │   ├── coalesce.py      # ~8 ms move accumulator
│       │   ├── factory.py       # builds real injectors (Windows-only)
│       │   └── hotkeys.py       # panic global hotkey
│       ├── screen/
│       │   ├── capture.py
│       │   ├── cursor.py        # Windows cursor capture + secure desktop
│       │   ├── cursor_types.py  # cursor image and snapshot types
│       │   ├── cursor_render.py # cursor compositing and cropping
│       │   ├── idle.py          # static-frame skip + idle cadence
│       │   └── streamer.py      # frame loop, adaptive quality
│       ├── files/
│       │   └── transfer.py      # sanitizing, hashing, size limits
│       └── ui/
│           ├── tray.py
│           └── qr.py
└── mobile/                      # Flutter app (Milestone 6+)
    ├── lib/
    │   ├── core/                # protocol client, pinning, models, storage
    │   ├── features/            # connect, home, touchpad, keyboard, screen, media, files, settings
    │   ├── state/               # Riverpod connection/settings controllers
    │   └── main.dart
    ├── test/                    # protocol, pinning, QR, settings tests
    └── tool/smoke_client.dart   # live core pairing/client smoke
```

## Endpoints (all on the one TLS port, default 8765)
| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/` | none | Web client; `?code=&fp=` prefills pairing/verification |
| `POST` | `/pair` | one-time code | Issue device token |
| `GET` | `/ws` | device token in `hello` | WebSocket upgrade |

mDNS advertises `_pocketdesk._tcp` with TXT `name=<server name>`, `v=1`, `port=<port>`. **Never** put codes, tokens or fingerprints in mDNS TXT records.

## Data flow
1. Server starts → loads/creates cert + config → starts the single `aiohttp` TLS site → advertises mDNS → shows QR (`https://<ip>:8765/?code=<one-time-code>&fp=<cert-fingerprint>`).
2. Client scans QR → landing page shows the fingerprint for manual verification (Flutter verifies programmatically) → POSTs one-time code + device name to `/pair` → receives a long-lived device token and stores it.
3. Client opens `wss://<ip>:8765/ws`, sends `hello` with token within 5 s → server replies `hello_ok` with current `caps`.
4. Client sends input events; server validates against pydantic models and injects via interfaces. If screen view is on, server pushes `0x01` binary JPEG frames; file uploads arrive as `0x02` chunks.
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
| `config_dir` | OS user config dir | Holds cert, token store, settings |
| `server_name` | machine hostname | Shown in `hello_ok` and mDNS |
| `pairing_code_ttl_s` | `120` | |
| `max_pair_attempts` | `5` | Per code |
| `ip_lockout_minutes` | `5` | |
| `pairing_global_rate_per_min` | `20` | |
| `max_file_size_bytes` | `2147483648` | 2 GiB |
| `allow_executables` | `false` | |
| `allow_system_actions` | `false` | Gates `system` cap |
| `max_concurrent_transfers` | `2` | |
| `file_transfer_idle_timeout_s` | `300` | Idle uploads are discarded and quota is released; minimum 1, cannot be disabled |
| `panic_hotkey` | `ctrl+alt+shift+p` | |
| `screen_capture_cursor` | `true` | Composite the cursor into frames (off = faster capture) |
| `log_level` | `INFO` | Never logs tokens/codes/text |

Client settings (Flutter): `sensitivity` 1.0 (0.5–3), `scroll_speed` 1.0, `natural_scrolling` true, `haptics` true, `theme` system. Screen `fps`/`quality`/`scale` are sent per `screen_start` (currently 15/60/0.5; M8 presets are pending). These are applied client-side before sending; the server does no scaling.

## Platform notes
Windows is the only v1 target. macOS and Linux server support is frozen out of
the active roadmap; existing notes below are retained for reference and code is
preserved.

Windows secure desktop, lock screen, sign-in screen and UAC prompt support is a
required product feature. The service/agent path detects the desktop state
(`desktop.py`), checks LocalSystem access in the active console session and
switches capture/input worker threads to the active input desktop
(`secure_desktop.py`), reports state over authenticated agent IPC, and keeps
an authorized session connected while releasing held input across a
transition. The Windows service wrapper launches the agent as LocalSystem in
the active console session and restarts it when it exits or the session
changes. IPC uses an ACL-restricted named pipe, with token-protected loopback
TCP as the fallback. Unattended sessions still require an unlocked desktop.
Real Windows 10/11 verification is still open, and Windows security is not
weakened or bypassed to provide it.

- **Windows:** Unicode text via `SendInput(KEYEVENTF_UNICODE)`.
- **macOS:** requires Accessibility + Screen Recording permissions; detect and guide the user. Unicode via clipboard paste fallback. `cmd` maps to ⌘, `win` is ignored.
- **Linux:** X11 supported; Wayland is unsupported in v1 (documented, not detected as a capability). Unicode via clipboard paste fallback; `loginctl`/`systemctl` for system actions.
