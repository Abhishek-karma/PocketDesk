# PocketDesk v0.1.5 — Pairing approval, system audio streaming & reliability fixes

PocketDesk v0.1.5 adds explicit PC Allow/Deny approval for new v2 pairings,
optional Windows system-audio streaming to the phone, and a round of
reliability, input, layout and test improvements.

## Highlights

- **PC pairing approval:** every new v2 pairing (`pair_request` and `/pair` with
  a device public key) now requires **Allow** on the PC before a device record
  is issued. Requests show a tray notification and pending Allow/Deny controls
  in the tray and desktop window; 30 s without an answer is a denial
  (`pairing_denied`).
- **System audio streaming (Windows):**
  - Off by default in the **Media** tab with **Start audio** / **Stop audio**
    and local **Mute audio**.
  - Captures the default PC playback device via WASAPI loopback and encodes
    20 ms Opus frames (`0x03` binary frames); never captures a microphone.
  - New `audio.listen` permission: new key-paired devices get it by default,
    while existing records and legacy tokens keep their stored permissions and
    need it enabled on the PC.
  - Bounded drop-old buffers (server queue ≤ 3 frames / ~60 ms, phone decoder
    queue ≤ 4 packets), target < 200 ms latency; stops on Stop, disconnect,
    revoke, permission removal, pause, panic/Stop all and server stop.
  - Requires the optional Windows audio backend (`soundcard`/`opuslib` and
    `libopus-0.dll`); the server omits the `audio` capability when unavailable.
- **Connection reliability:**
  - Clock skew (`hello_v2` timestamp > 300 s) returns `error: clock_skew` with
    close **4407** and no longer deletes paired credentials; nonce replay
    protection stays intact.
  - The phone reconnects after ~15 s without a pong.
  - A changed PC IP is rediscovered over mDNS while certificate and server
    identity pinning are still enforced.
- **Input reliability:**
  - Touchpad moves are coalesced to ~100 messages/s and pending moves flush
    before clicks/releases; `up`, key-up and pointer-up releases (and
    `audio_stop`) are never rate-limited.
  - Keyboard batches queued key presses with additive `key_batch` (1–64
    presses, capability-gated) and merges adjacent text, paced by client token
    buckets below the server limits without reordering input.
- **Layout & tests:** fixed large-font and small-phone landscape overflows in
  the keyboard header, settings chips, gesture guide and shortcut dialog;
  server tests mock the private LAN interface in `conftest.py` so they run
  without a private adapter.

## Notes

- **Verified by CI:** Linux `server` (`ruff`, `mypy`, `pytest`, `pip-audit`),
  `server-windows` (`pytest` on Windows), `windows-package` (`PocketDesk.exe`
  + `PocketDesk-0.1.5-Setup.exe` + checksums), `mobile` (`flutter analyze`,
  `flutter test`, debug APK), and `android-release-verify` (signed release APK).
- **Still unverified on physical hardware:** real Windows WASAPI loopback +
  Opus capture with `libopus-0.dll`, actual Android MediaCodec/AudioTrack
  playback and < 200 ms latency, physical pairing approval UI/notifications,
  live mDNS rediscovery across real Wi-Fi, and clean install/upgrade/uninstall.
- **Known limits:** Windows EXEs are not yet Authenticode-signed (SmartScreen
  warning). `PocketDeskHelper` remains opt-in via PowerShell scripts.
