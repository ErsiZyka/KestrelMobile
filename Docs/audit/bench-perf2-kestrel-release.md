# Benchmark — perf2-kestrel-release

- Package: `app.kestrel.mobile`
- Activity: `app.kestrel.mobile/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 577 ms |
| Cold start runs | 526/577/733 ms |
| PSS after Home settle | 78395 KB |
| PSS after scripted flow | 86464 KB |
| App CPU during flow (~26 s) | 4240 ms |
| Frames rendered (gfxinfo) | 603 |
| Janky frames | 18 |
| Frame p50 / p90 / p99 | 7ms / 23ms / 61ms ms |
| Missed vsync | 1 |
| Addon requests during flow | 0 total / 0 catalog / 0 manifest / 0 meta |
