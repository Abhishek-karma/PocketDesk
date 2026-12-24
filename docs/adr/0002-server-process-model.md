# ADR-0002 — Split the Windows server into a background service and an interactive agent

- Status: accepted
- Date: 2026-12-21
- Related: `docs/AUDIT.md` §3.4, `docs/ARCHITECTURE-REMOTE.md` §2.1, `docs/ROADMAP-REMOTE.md` R4

## Context

Today the packaged server is a single process started by the user or by the
optional common Startup shortcut created by the per-machine installer. It owns
the tray, QR, panic hotkey, network listener, token store, screen capture
(`mss` + Win32 cursor APIs) and input injection (`SendInput`, `pynput`). This
works for attended LAN use.

Unattended access needs the server before any user logs in. On Windows a
service runs in session 0: it cannot capture the interactive desktop or inject
input into the user session. DPI awareness is also process-global, and mixing
capture with unrelated network code makes failures harder to isolate.

## Decision

- Split into:
  1. **Service:** settings, identity keys, device store, policy, network
     listeners, rendezvous/relay links, session manager and audit.
  2. **Interactive user agent:** screen capture, encoding, injectors,
     `InputArbiter`, tray UI, approval UI and panic hotkey.
- Local IPC uses an ACL-restricted named pipe on Windows, with token-protected
  loopback TCP as the fallback. The service authenticates the agent with the
  pipe ACL and the shared IPC token, then passes per-connection session handles;
  the agent never opens network listeners or decides trust. Device tokens never
  cross IPC. A second agent connection is rejected.
- If no user is logged in, the service advertises no desktop capability
  (`screen`, `mouse`, `keyboard`, `media`, `system`) and rejects those requests
  with `not_available`; it reports "no active desktop". An authenticated session
  may remain for status and other permitted features. It never unlocks the lock
  screen.
- Secure desktop, lock-screen, sign-in and UAC support is a required product
  feature. It is implemented through this service/agent architecture: the
  agent detects the desktop state, requires LocalSystem access in the active
  console session to open and switch to the Winlogon desktop, reports state
  over authenticated IPC (named pipe or loopback token plus a per-connection
  session handle), and the service updates capabilities while keeping
  authorized sessions alive and releasing held input across a transition. It
  must not weaken UAC or Windows security. The Windows service wrapper launches
  and supervises the LocalSystem agent in the active console session, and the
  installer configures the service account and shared-state ACL. Real Windows
  10/11 verification remains open.
- The current single-process mode stays as a supported portable/development
  mode until the split passes tests.

## Consequences

- More Windows install/code: service registration, recovery, pipe security,
  agent lifecycle and reconnection.
- Panic/pause ownership must be explicit (service owns policy state; agent
  triggers panic from the hotkey).
- Unattended startup becomes possible without weakening Windows session
  isolation.
- The installer needs an optional admin service step; the portable EXE must
  keep working for users who do not want a service.
