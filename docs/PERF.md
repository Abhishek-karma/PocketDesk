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
