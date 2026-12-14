# AGENTS.md — Instructions for the coding agent

You are building **PocketDesk**: an app that lets a phone control a PC over the local network (touchpad, keyboard, screen view, media/presentation controls, file transfer).

Read these files **in this order** before writing code:
1. `README.md` — what and why
2. `docs/ARCHITECTURE.md` — components, stack, folder layout
3. `docs/PROTOCOL.md` — the wire protocol (source of truth for messages)
4. `docs/SECURITY.md` — non-negotiable security rules
5. `docs/FEATURES.md` — per-feature acceptance criteria
6. `docs/ROADMAP.md` — milestone checklist; work top to bottom
7. `docs/TESTING.md` — how to verify your work

## Working rules
- Work **one milestone at a time** from `docs/ROADMAP.md`. Do not start the next until the current one's acceptance criteria pass.
- When a task is done, tick its checkbox in `ROADMAP.md` in the same commit.
- `docs/PROTOCOL.md` is the contract. If you must change a message, update the doc **first**, bump `protocol_version` if breaking, then change both server and client.
- Never skip `docs/SECURITY.md`. No feature ships without auth. No hardcoded secrets.
- Prefer small, typed, tested modules. No giant files (>400 lines: split).
- Ask the human before: adding a paid dependency, changing the stack, or exposing anything beyond the LAN.
- Do not copy branding, names, icons, or assets from Monect or any other product. This is an independent implementation.

## Locked decisions (do not re-litigate without asking)
- Networking: **one `aiohttp` TLS port (8765)** serves web client, `/pair` and `/ws`. `websockets` is not a dependency.
- TLS pinning: Flutter verifies programmatically; the web client requires a one-time manual fingerprint check ("I verified this fingerprint") before storing a token.
- Documentation: the six spec files live in `docs/`; `README.md` and this file stay at the root.
- Gamepad emulation is out of scope: no `vgamepad`, ViGEmBus, `pad` messages or gamepad UI.
- Protocol v1 is not released. Refine the docs freely until Milestone 1 passes; after that, `PROTOCOL.md` §9 versioning applies.

## Commands (keep these working; update here if they change)
```bash
# server
cd server && python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pocketdesk                # run server
pytest                              # tests
ruff check . && ruff format .       # lint/format
mypy src                            # types

# mobile (Milestone 6+)
cd mobile && flutter pub get && flutter run
flutter test

# windows packaging (from the repo root; installs PyInstaller into server/.venv)
cd server && pip install -e ".[dev,packaging]"
cd .. && powershell -ExecutionPolicy Bypass -File packaging/build_windows.ps1
```

## Definition of done (every task)
- Code compiles/lints clean; tests added or updated and passing.
- Behaviour matches the acceptance criteria in `FEATURES.md`.
- Docs updated if behaviour or protocol changed.
- Short commit message in the form `feat(input): add two-finger scroll`.

## Code style
- Python 3.11+, type hints everywhere, `ruff` defaults, `asyncio` for I/O, `pydantic` for message models.
- Dart: `flutter_lints`, Riverpod for state, feature-first folders.
- Log with the `logging` module (server) — never log tokens or typed text.
