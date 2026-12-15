# Benchmark — envcheck-nuvio-release

- Package: `com.nuvio.app`
- Activity: `com.nuvio.app/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 781 ms |
| Cold start runs | 781/935/665 ms |
| PSS after Home settle | 80321 KB |
| PSS after scripted flow | 93760 KB |
| App CPU during flow (~26 s) | 4580 ms |
| Frames rendered (gfxinfo) | 533 |
| Janky frames | 93 |
| Frame p50 / p90 / p99 | 27ms / 46ms / 85ms ms |
| Missed vsync | 20 |
| Addon requests during flow | 1 total / 1 catalog / 0 manifest / 0 meta |
