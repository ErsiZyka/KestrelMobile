# Benchmark — baseline2-nuvio-release

- Package: `com.nuvio.app`
- Activity: `com.nuvio.app/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 649 ms |
| Cold start runs | 579/653/649 ms |
| PSS after Home settle | 86024 KB |
| PSS after scripted flow | 90526 KB |
| App CPU during flow (~26 s) | 4160 ms |
| Frames rendered (gfxinfo) | 586 |
| Janky frames | 18 |
| Frame p50 / p90 / p99 | 7ms / 23ms / 69ms ms |
| Missed vsync | 2 |
| Addon requests during flow | 1 total / 1 catalog / 0 manifest / 0 meta |
