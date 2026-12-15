# Benchmark — cinematic-kestrel-release

- Package: `app.kestrel.mobile`
- Activity: `app.kestrel.mobile/com.nuvio.app.launcher.AppIconDefault`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | 957 ms |
| Cold start runs | 874/957/1415 ms |
| PSS after Home settle | 83204 KB |
| PSS after scripted flow | 98066 KB |
| App CPU during flow (~26 s) | 3120 ms |
| Frames rendered (gfxinfo) | 463 |
| Janky frames | 101 |
| Frame p50 / p90 / p99 | 26ms / 46ms / 65ms ms |
| Missed vsync | 18 |
| Addon requests during flow | 6 total / 0 catalog / 0 manifest / 0 meta |
