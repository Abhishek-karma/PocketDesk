# AGENTS.md — Instructions for the coding agent

You are building **PocketDesk**: a remote-access product with one Android client
(Flutter) and one Windows server. It lets a phone use a PC from the same LAN or
from the internet.

## Product scope
- **PC Remote:** touchpad, mouse, keyboard, shortcuts. Low-latency control.
- **Remote Desktop:** live screen streaming with remote input, plus file
  transfer (phone → PC now; PC → phone is later).
- **Connectivity:** LAN (works today) and internet (new phase; needs a
  rendezvous and relay component, see `docs/ARCHITECTURE-REMOTE.md`).
- **Access modes:** attended access (person at the PC approves or pairs) and
  secure unattended access (pre-approved device, PC-side toggle, no lock-screen
  control).
- **Clients:** one Android app and the PC server. No desktop client. The
  browser client that the server already serves must keep working as a
  secondary LAN client.

## Read these files in this order before writing code
1. `README.md` — what and why
2. `docs/ARCHITECTURE.md` — the current (v1 LAN) architecture and folder layout
3. `docs/ARCHITECTURE-REMOTE.md` — target modular architecture for LAN + internet
4. `docs/PROTOCOL.md` — current wire protocol v1 (source of truth for v1)
5. `docs/PROTOCOL-V2.md` — approved protocol design for sessions, device identity and transport profiles
6. `docs/SECURITY.md` — non-negotiable v1 security rules
7. `docs/THREAT-MODEL.md` — threats added by internet access, relay and unattended mode
8. `docs/FEATURES.md` — per-feature acceptance criteria
9. `docs/ROADMAP.md` — v1 milestones; `docs/ROADMAP-REMOTE.md` — next-phase plan
10. `docs/TESTING.md` — how to verify your work
11. `docs/AUDIT.md` — repository audit, weaknesses and open questions
12. `docs/adr/` — architecture decision records for the next phase

## Working rules
- Work **one milestone at a time** from the active roadmap. Do not start the
  next milestone until the current one's acceptance criteria pass.
- When a task is done, tick its checkbox in the roadmap in the same commit.
- Protocol docs are the contract. If you must change a message, update the doc
  **first**, bump the protocol version if the change is breaking, then change
  server and client together. v1 changes are additive only.
- Never skip the security docs. No feature ships without authentication. No
  hardcoded secrets.
- Do not rewrite working components without evidence. Prefer small, typed,
  tested modules. No giant files (>400 lines: split in a behaviour-neutral
  commit). No unnecessary dependencies, abstractions or feature removal.
- Ask the human before: adding a paid dependency, changing the stack, or
  committing to hosted public infrastructure (relay, TURN, accounts).
- Keep the commit scope small. Do not mix a layout change with a protocol
  change.
- Do not copy branding, names, icons, or assets from Monect or any other
  product. This is an independent implementation.

## Locked decisions (do not re-litigate without asking)
- **LAN networking:** one `aiohttp` TLS port (8765) serves the web client,
  `/pair` and `/ws`. `websockets` is not a dependency.
- **LAN TLS pinning:** Flutter verifies the certificate fingerprint
  programmatically; the web client requires a one-time manual fingerprint check.
- **Current wire protocol:** `docs/PROTOCOL.md` v1 is deployed and additive
  only. A new version or a new transport profile must not break it.
- **Internet access:** a self-hostable encrypted byte relay is the v2.0
  internet path. Direct connection is optional after R8 and needs its own ADR;
  WebRTC/H.264 is deferred to R9. The relay forwards opaque end-to-end TLS
  bytes and must never terminate TLS or hold device, server or session private
  keys. The phone verifies the pinned host identity key and server signature
  independent of the relay (see `docs/adr/0003-internet-transport.md`).
- **Cryptography:** evaluate crypto/key-storage dependencies before adoption;
  never implement custom cryptography. Relay hosting provider, domain, owner
  and budget need a human decision (none is chosen in these docs).
- **Protocol downgrade:** v1 LAN stays frozen; v2 handshake handles new flows.
  Legacy bearer tokens are LAN-only. A legacy token used through `hello_v2`
  gets the least-privilege v2 permission set; v1 `hello` keeps v1 behaviour.
  Internet profiles reject v1/legacy auth, and a v2 client never falls back
  silently (see `docs/adr/0004-device-identity-and-sessions.md`).
- **Unattended sessions:** require an active unlocked Windows desktop. Absolute
  expiry (default 7 days) and idle timeout (default 900 s) cannot be disabled;
  only accepted user activity resets idle (see `docs/adr/0005-access-policy-attended-unattended.md`).
- **Windows process model:** the unattended server will be split into a
  background service and an interactive user agent. Only the interactive agent
  captures the screen and injects input (see `docs/adr/0002-server-process-model.md`).
- **Identity:** the long-lived bearer token stays valid for v1 LAN only. New
  work adds a per-device key pair and session grants; do not silently drop the
  token path.
- **Gamepad emulation and audio streaming are out of scope.**
- Documentation lives in `docs/`; `README.md` and this file stay at the root.

## Commands (keep these working; update here if they change)
```bash
# server
cd server && python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pocketdesk                # run server
pytest                              # tests
ruff check . && ruff format .       # lint/format
mypy src                            # types

# mobile
cd mobile && flutter pub get && flutter run
flutter analyze
flutter test

# windows packaging (from the repo root; installs PyInstaller into server/.venv)
cd server && pip install -e ".[dev,packaging]"
cd .. && powershell -ExecutionPolicy Bypass -File packaging/build_windows.ps1
```
If Flutter is not on `PATH`, use the SDK path set up for the workspace
(`$HOME/tools/flutter/bin/flutter` in the Freebuff VM).

## Definition of done (every task)
- Code compiles/lints clean; tests added or updated and passing.
- Behaviour matches the acceptance criteria in `docs/FEATURES.md` or
  `docs/ROADMAP-REMOTE.md`.
- Docs updated if behaviour or protocol changed.
- Security tests or threat-model checks for the change are covered.
- Short commit message in the form `feat(input): add two-finger scroll`.

## Code style
- Python 3.11+, type hints everywhere, `ruff` defaults, `asyncio` for I/O,
  `pydantic` for message models. Never log tokens, codes or typed text.
- Dart: `flutter_lints`, Riverpod for state, feature-first folders. Never store
  tokens or keys in `SharedPreferences`.
