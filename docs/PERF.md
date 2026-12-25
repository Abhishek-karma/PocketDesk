# Performance measurements

Milestone 7 performance pass. These are single-run localhost measurements of
the packaged Windows server (`PocketDesk.exe`, PyInstaller one-file, v0.1.0),
not a Wi-Fi benchmark. Re-run on the target LAN before release.

## Test host

| Item | Value |
|---|---|
| CPU | AMD Ryzen 5 5600G, 6 cores / 12 logical processors |
| RAM | 8 GB |
| OS | Windows 11 Pro |
| Display | 1920x1080 |
| Client | Python 3.14 `aiohttp` WSS client on the same PC (`wss://127.0.0.1`) |
| Server | Portable `dist\PocketDesk.exe`, temporary config dir, port 18766 |

CPU is reported both as **percent of one logical core** (the sampler's native
unit) and as **percent of the 12-thread machine** (one-core value / 12). Task
Manager shows the latter.

## Method

- Idle: 8 s sample after startup with no client connected.
- RTT: 20 WebSocket `ping`/`pong` round trips, 50 ms apart.
- Streaming: `screen_start` at 15 fps, quality 60, scale 0.5 for 10 s; every
  frame acknowledged. The server used real `mss` capture, not a fake screen.
- File: one 50 MB upload in 32 KiB chunks with SHA-256 verification.
- CPU sampled from the server process tree (PyInstaller parent + child) every
  250 ms; the one-core percentage is CPU-time delta / wall-time delta.

## Results

| Metric | Result |
|---|---|
| Idle CPU | 0.8% of one core (~0.07% of PC) |
| RTT average / p95 | 1.31 ms / 2.13 ms (localhost) |
| Stream rate | 11.9 fps |
| Average screen frame | 42.8 KB (1920x1080 source, 0.5 scale, q60 JPEG) |
| Streamed data | 5.0 MB over 10 s (~0.5 MB/s) |
| Streaming CPU | 48.6% of one core (~4.1% of PC) |
| 50 MB upload | 0.41 s, 120.9 MB/s |
| Upload CPU | 60.0% of one core (~5.0% of PC) |

## Targets from `TESTING.md`

| Target | Status |
|---|---|
| RTT < 20 ms idle on 5 GHz Wi-Fi | Localhost passes (1.31 ms); real Wi-Fi not measured |
| Input-to-cursor < 50 ms | Not measured — this pass did not move the real cursor |
| Screen view >= 10 fps at 1080p | Passes at 0.5 scale (11.9 fps) |
| PC CPU < 25% at defaults | Passes by total CPU (~4.1%); one core sees ~49% during capture |

## Interpretation and limits

- Streaming cost is dominated by JPEG encoding on one core. Total machine CPU
  stays low on this 6-core/12-thread host; a 2-core laptop will show a larger
  share of total CPU for the same work.
- Full-scale 1080p streaming, 4K monitors, 30 fps, and multiple monitors were
  not measured. Lower `fps`, `quality`, or `scale` if the target PC struggles.
- File throughput is localhost disk/TLS throughput, not Wi-Fi throughput. A
  real 5 GHz LAN and phone storage will be slower; the 500 MB manual test is
  still required.
- Localhost RTT excludes Wi-Fi and phone scheduling. Expect a few milliseconds
  of LAN RTT; the protocol's ping reflects the full client/server path.
- Input-to-cursor latency needs a physical mouse/cursor measurement and is left
  to the release checklist so the test suite never moves the real pointer.

## R11 local measurements (2026-12-22)

R11 started after R10 completion. These are local measurements only. They use
the Linux dev VM and in-process servers unless noted. They are not a Windows,
Wi-Fi or physical-phone benchmark.

### Available measurements

| Metric | Measured value | Method / host | Limitation |
|---|---|---|---|
| Idle CPU | 0.8% of one logical core (~0.07% of PC) | M7 localhost packaged Windows server | Older M7 number; not rerun for v2 |
| RTT average / p95 | 1.31 ms / 2.13 ms | 20 localhost WebSocket ping/pong | No Wi-Fi or relay measurement |
| Stream rate | 11.9 fps at 0.5 scale, quality 60 | M7 10-second screen stream | Not full 1080p; static desktop CPU not measured |
| Streaming CPU | 48.6% of one logical core (~4.1% of PC) | M7 packaged server | JPEG encode on one core |
| 50 MB upload | 0.41 s, 120.9 MB/s | M7 localhost TLS upload | LAN only |
| Upload CPU | 60.0% of one logical core (~5.0% of PC) | M7 packaged server | LAN only |
| 500 MB relay upload | 511 s, SHA-256 verified | R10 in-process relay test, paced at about 1 MB/s | Test-paced, not throughput; CPU not measured |
| Peak RSS, 500 MB relay upload | about 106 MiB | R10 in-process relay test | No 30-minute stream soak |
| Relay functional checks | 4 passed in `test_relay_exit.py` | In-process relay, v2 device-key session | No hosted two-network or physical phone |
| 30-minute stream soak | 26,488 frames, 14.7 fps; RSS 103.5 -> 105.8 MiB (+2.2%); CPU 6.0% of one core; 0 errors; no stuck input | `test_soak.py` on Linux VM, fake 40 KB frames, loopback client, 1800 s | In-process server and fake capture; not Windows, Wi-Fi or a physical phone |

### Not measured

- Relay RTT, screen start latency, touchpad rate, and relay throughput on a real network.
- CPU for the 500 MB relay upload (skipped by owner decision on 2026-12-22).
- 8-hour unattended soak with idle expiry and reconnect cycles.
- 30-minute stream soak on a physical phone and on Windows.
- Android physical-device QA and Windows 10/11 clean-machine install/uninstall.
- Threat-model review sign-off.

### Waivers recorded

- R10 hosted physical-device check: skipped by owner decision on 2026-12-22.
- R10 local 500 MB/CPU rerun: skipped by owner decision on 2026-12-22.

### R11 soak test

The opt-in soak test ran on 2026-12-23 in the Linux dev VM:

```bash
cd server && POCKETDESK_SOAK_SECONDS=1800 .venv/bin/python -m pytest tests/test_soak.py -s -q
```

It streams changing 320x180 frames (40 KB JPEG) at 15 fps with pointer drag,
clicks, taps, key presses and pings mixed in. It fails on server ERROR logs,
stuck input, a stalled stream, or RSS growth above 10% after warm-up. Result:
passed in 1800 s (26,488 frames, 14.7 fps, RSS +2.2%, 6.0% of one core,
zero errors). The default test run skips it unless `POCKETDESK_SOAK_SECONDS`
is set; the 8-hour unattended soak is still open.

### M8 Windows measurements (2026-12-25)

Measured on the Windows 11 test host (Ryzen 5 5600G, 1920x1080) on `main`
at `59d689f`, in-process `ScreenStreamer` with real `mss` capture and Pillow
JPEG encode. No input was injected. Reproduce with
`cd server && .venv/Scripts/python.exe tools/perf_pass.py`.

| Metric | Result | Method |
|---|---|---|
| Idle server CPU | 0.0% of one core | 8 s sample, no client |
| Static desktop, Balanced (15/60/0.5) | 0 encoded frames in 8 s; 4.5% of one core (~0.4% of PC) | after 12 s idle settle; unchanged frames skipped, 1 fps capture/signature |
| Static desktop, Sharp (20/80/0.75) | 0 encoded frames in 8 s; 4.7% of one core (~0.4% of PC) | after 12 s idle settle; unchanged frames skipped |
| Changing 1080p, Balanced | 12.9 fps, 8.8 KB/frame, 42.0% of one core (~3.5% of PC) | synthetic changing BGRA source, 8 s, immediate acks |
| Changing 1080p, Sharp | 16.1 fps, 19.0 KB/frame, 72.1% of one core (~6.0% of PC) | synthetic changing BGRA source, 8 s, immediate acks |

Status against M8 targets:

- Static desktop `< 5%` of one core: **passes on this host** (4.5–4.7% steady
  state after the 12 s idle settle, zero frames encoded/sent). The earlier
  M7 streaming measurement was ~48.6% of one core.
- Streaming total PC CPU `< 25%`: **passes** (~3.5–6.0% of the 12-thread
  machine for Balanced/Sharp).
- The synthetic 1080p frames are solid-color and compress unusually well
  (8.8 KB Balanced, 19.0 KB Sharp) compared with the ~42.8 KB typical desktop
  frame in M7. Expect real-content fps between the M7 and synthetic numbers.
- Limits: this ran in-process (not the packaged EXE), with a synthetic
  changing source for the encode rows; no Wi-Fi/phone path, multi-monitor or
  Windows 10 measurement. Physical-device and 30-minute phone soak checks
  remain open release gates.
