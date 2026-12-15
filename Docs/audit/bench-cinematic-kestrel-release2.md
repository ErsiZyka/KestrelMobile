# Benchmark — cinematic-kestrel-release2

- Package: `app.kestrel.mobile`
- Activity: `app.kestrel.mobile/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 754 ms |
| Cold start runs | 754/933/685 ms |
| PSS after Home settle | 79863 KB |
| PSS after scripted flow | 85801 KB |
| App CPU during flow (~26 s) | 3410 ms |
| Frames rendered (gfxinfo) | 447 |
| Janky frames | 120 |
| Frame p50 / p90 / p99 | 27ms / 48ms / 89ms ms |
| Missed vsync | 31 |
| Addon requests during flow | 0 total / 0 catalog / 0 manifest / 0 meta |
