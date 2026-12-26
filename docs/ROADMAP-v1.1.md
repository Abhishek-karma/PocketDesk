# PocketDesk: upcoming features (v1.1+)

Status: **v1.1 approved and in progress (LAN-only, for your own PC).** Effort levels are rough guesses.

## Before any new feature (v0.1.x)

- [ ] Clean install on Windows 10/11, then pair by QR and by manual code
- [ ] Type Unicode, then confirm click, backspace and scroll still work (QA-001)
- [ ] Verify QR and manual pairing on a real phone (QA-011, QA-012)
- [ ] Drop Wi-Fi mid-drag and confirm nothing stays stuck
- [ ] Upload a 500 MB file and compare hashes
- [ ] Revoke the phone and test the panic hotkey
- [ ] Stream for 30 minutes and record fps, CPU and input delay

## v1.1: daily value, low effort

| Feature | What it does | Done when | Status |
|---|---|---|---|
| Android share target | "Share → PocketDesk" sends a file or photo | The file arrives in `Received` with a matching hash | Implemented; automated tests pass (real Android check pending) |
| Clipboard text | Send or fetch text, only on a button tap | Unicode survives both ways; contents are never logged | Implemented; automated tests pass (real Windows/Android check pending) |
| Custom shortcuts | Save your own hotkey buttons | Buttons persist after restart and use only allowed keys | Implemented; automated tests pass (real Android restart check pending) |

Voice typing: first test your phone keyboard's dictation. Build nothing if it already works.

## v1.2: medium effort

| Feature | Note |
|---|---|
| Wake-on-LAN | Depends on PC hardware and settings |
| PC → phone file send | Started from the PC, accepted on the phone |
| App launcher | Only apps approved on the PC; no free-form commands |
| Presentation timer | Elapsed time with vibration alerts |
| Multiple saved PCs | One pairing record per PC |

## Later, only if needed: high effort

- **H.264 video:** only if JPEG misses the targets (at least 10 fps, CPU under 25%)
- **PC audio on the phone:** keeping it in sync is hard

## Not planned

Internet relay, unattended access, UAC and lock-screen control.

## Rules for adding a feature

1. Add it to `REQUIREMENTS.md` with acceptance criteria first.
2. Keep TLS, certificate pinning, rate limits and permissions.
3. One feature per branch, with tests.
4. Don't mark it verified until it has run on a real device.
