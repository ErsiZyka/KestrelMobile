# Benchmark — final-kestrel-release

- Package: `app.kestrel.mobile`
- Activity: `app.kestrel.mobile/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 774 ms |
| Cold start runs | 774/1121/535 ms |
| PSS after Home settle | 78233 KB |
| PSS after scripted flow | 90073 KB |
| App CPU during flow (~26 s) | 5370 ms |
| Frames rendered (gfxinfo) | 601 |
| Janky frames | 26 |
| Frame p50 / p90 / p99 | 18ms / 30ms / 69ms ms |
| Missed vsync | 2 |
| Addon requests during flow | 0 total / 0 catalog / 0 manifest / 0 meta |
