# AGENTS.md — Instructions for the coding agent

You are building **PocketDesk**: a LAN-only remote-access product with one
Android client (Flutter) and one Windows server running as a normal-user tray
app. It lets a phone use a PC on the same private network.

## Product scope (v1)
- **Requirements and acceptance criteria:** `docs/REQUIREMENTS.md` is the
  source of truth.
- **PC Remote:** touchpad, mouse, keyboard, shortcuts, Unicode text.
- **Remote Desktop:** live screen viewing and control, plus phone → PC file
  upload with SHA-256 verification.
- **Media & presentation keys.**
- **Pair once** by QR or manual code; reconnect automatically.
- **PC control:** the tray shows connected devices and can disconnect or
  revoke them; the panic hotkey stops everything.
- **Connectivity:** LAN only. Keep TLS, certificate pinning, rate limits and
  private-network-only access.
- **Clients:** one Android app and the PC server. No browser client, no desktop
  client.
- **Not in current `v0.1.2` LAN build (long-term roadmap):** internet relay,
  NAT traversal, unattended pre-sign-in access, PC-to-phone file transfer.
  (Audio, iOS, browser client, and gamepad emulation are out of scope.)
- **Secure desktop (merged opt-in helper on `main` since `v0.1.2`):** Windows
  lock/sign-in/UAC screen viewing and control run only via the optional
  zero-network `PocketDeskHelper` service and local named-pipe IPC
  (`docs/adr/0009-secure-desktop-helper.md`). The tray app remains the only
  network listener; pre-sign-in (reboot before logon) is **not yet implemented**.

## Read these files in this order before writing code
1. `README.md` — what and why
2. `docs/REQUIREMENTS.md` — requirements, statuses and testable acceptance criteria
3. `docs/ARCHITECTURE.md` — architecture and folder layout
4. `docs/PROTOCOL.md` — wire protocol v1 (source of truth for v1)
5. `docs/PROTOCOL-V2.md` — LAN device keys, sessions and permissions (v2)
6. `docs/SECURITY.md` — non-negotiable security rules
7. `docs/THREAT-MODEL.md` — LAN threats and mitigations
8. `docs/FEATURES.md` — per-feature acceptance criteria
9. `docs/ROADMAP.md` — milestones
10. `docs/TESTING.md` — how to verify your work
11. `docs/RELEASE-CHECKLIST.md` — release gates and physical-device matrix
12. `docs/WINDOWS-RECOVERY.md` — Windows install, upgrade, recovery and uninstall
13. `docs/adr/` — architecture decision records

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
- Ask the human before: adding a paid dependency or changing the stack.
- Keep the commit scope small. Do not mix a layout change with a protocol
  change.
- Do not copy branding, names, icons, or assets from Monect or any other
  product. This is an independent implementation.

## Locked decisions (do not re-litigate without asking)
- **LAN networking:** one `aiohttp` TLS port (8765) serves `/pair` and `/ws`
  (plus a minimal `/` notice). `websockets` is not a dependency.
- **LAN TLS pinning:** Flutter verifies the certificate fingerprint and the v2
  server identity fingerprint programmatically; a mismatch is rejected before
  authentication.
- **Current wire protocol:** `docs/PROTOCOL.md` v1 is deployed and additive
  only. v2 (`hello_v2` device keys, sessions, permissions) runs on the same
  LAN port and must not break v1.
- **Pairing flows:** the Flutter app flow is the only pairing flow (QR via
  `POST /pair` + `public_key`, manual via `pair_request`, v2 `hello_v2` with
  v1 fallback). The browser client and its pairing flow were removed.
- **Cryptography:** use vetted libraries (`cryptography` Ed25519); never
  implement custom cryptography.
- **Protocol downgrade:** v1 LAN stays frozen. Legacy bearer tokens are LAN
  only. A legacy token used through `hello_v2` gets the least-privilege v2
  permission set; v1 `hello` keeps v1 behaviour only for non-key-paired legacy
  devices. A key-paired v2 client never falls back silently (see
  `docs/adr/0004-device-identity-and-sessions.md`).
- **Access model:** current `v0.1.2` build is LAN attended use plus optional
  signed-in-session secure-desktop control via `PocketDeskHelper`. Unattended
  pre-sign-in access, internet connectivity, and encrypted relay are long-term
  requirements (designed/planned, not yet implemented in `main`).
- **Windows process model:** the normal-user tray app is currently the only
  network listener. The optional zero-network `LocalSystem` helper service
  (`PocketDeskHelper`) handles secure-desktop (`Winlogon`/UAC) capture and
  `SendInput` only over the ACL-restricted named pipe
  `\\.\pipe\PocketDeskHelper` (`docs/adr/0009-secure-desktop-helper.md`,
  `docs/adr/0010-audit-remediation-and-architecture.md`).
- **File safety:** always enforce the sanitizer, SHA-256 verification, quotas
  and the blocked executable extension list (`docs/SECURITY.md` §8).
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
(`$HOME/tools/flutter/bin/flutter` in the Freebuff VM; on this machine the SDK
is at `C:/tools/flutter-sdk/flutter/bin`).

## Definition of done (every task)
- Code compiles/lints clean; tests added or updated and passing.
- Behaviour matches the acceptance criteria in `docs/REQUIREMENTS.md` or
  `docs/FEATURES.md`.
- Docs updated if behaviour or protocol changed.
- Security tests or threat-model checks for the change are covered.
- Short commit message in the form `feat(input): add two-finger scroll`.

## Code style
- Python 3.11+, type hints everywhere, `ruff` defaults, `asyncio` for I/O,
  `pydantic` for message models. Never log tokens, codes, keys or typed text.
- Dart: `flutter_lints`, Riverpod for state, feature-first folders. Never store
  tokens or keys in `SharedPreferences`.
