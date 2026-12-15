# Benchmark — baseline-nuvio-release

- Package: `com.nuvio.app`
- Activity: `com.nuvio.app/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 574 ms |
| Cold start runs | 506/574/654 ms |
| PSS after Home settle | 90499 KB |
| PSS after scripted flow | 101290 KB |
| App CPU during flow (~26 s) | 4230 ms |
| Frames rendered (gfxinfo) | 585 |
| Janky frames | 26 |
| Frame p50 / p90 / p99 | 18ms / 23ms / 93ms ms |
| Missed vsync | 2 |
| Addon requests during flow | 8 total / 1 catalog / 0 manifest / 0 meta |
