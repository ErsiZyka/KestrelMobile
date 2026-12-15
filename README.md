# Kestrel

Kestrel is an independent, performance-focused **Android** fork of
[Nuvio Mobile](https://github.com/NuvioMedia/NuvioMobile), licensed under GPLv3.
It is based on upstream commit `6ae08514` and is not affiliated with or endorsed by Nuvio.

## What changes in this fork

**Branding (Android only)**
- Rebranded to **Kestrel** (coral `#FF5A5F` + charcoal `#0B0C0E`) with new adaptive launcher icons,
  foreground/monochrome icons, splash logos, wordmark and auth background.
- `applicationId` `app.kestrel.mobile` (debug `app.kestrel.mobile.debug`,
  benchmark `app.kestrel.mobile.benchmark`), deep links `kestrel://` (plus `stremio://` for addon compatibility).
- User-visible strings rebranded across all 31 locales. Brand values are centralized in
  [`brand.properties`](brand.properties) and generated into `BrandConfig` (see [`Docs/BRANDING.md`](Docs/BRANDING.md)).
- The iOS wrapper under `iosApp/` is intentionally untouched and still upstream; the rebrand and performance
  work in this fork target Android.

**Independent from upstream services by default**
- No Nuvio backend, Supabase URL/key, avatar/member API, updater endpoint, community/donations links or
  `nuvio.tv` web links are used by default. The auth screen shows local-only onboarding; local profiles,
  addons and custom media servers work without an account.
- Hosted services, OAuth redirect settings, Android update repository and web links are optional and configured
  via `local.properties` (see [`Docs/BRANDING.md`](Docs/BRANDING.md)).
- Updater checks and GitHub release calls are disabled until `githubOwner`/`githubRepo` point to your repository.
- GPLv3 `LICENSE` and upstream Nuvio Mobile attribution are preserved in the app's Licenses & attributions page.

**Performance and packaging**
- Player: removed 4 Hz root UI recomposition and 4 Hz skip-effect restarts; snapshot tickers only while active;
  removed per-`time-pos` libmpv snapshot storm; ExoPlayer load control 15 s/45 s with a 64 MB byte cap;
  libmpv cache 48 MB forward / 16 MB back; shared now-playing artwork bitmap; reusable, bounded, parallel
  subtitle file cache.
- Network/cache/UI: in-memory 120 s catalog TTL cache with `forceRefresh` bypass; at most 3 concurrent addon
  manifest refreshes; Coil without global crossfade, 15% memory cache, 128 MB disk cache and explicit timeouts;
  card style/depth state hoisted to one subscription; locale applied once; lazy download store.
- Startup/build: no `largeHeap` (verified with real playback), no native debug symbols in release APKs,
  legacy `x86` release ABI removed (3 APK artifacts instead of 4), unused Gson/recyclerview pins cleaned up,
  baseline-profile generator fixed (fail-fast, new target package).
- Measured before/after: release APK arm64 69.43 → **69.13 MB**, total release artifacts 281 → **207.6 MB**,
  Home PSS after GC 81.3 → **78.2 MB**, duplicate catalog request during scripted navigation 1 → **0**,
  2,938 unit tests with only the 7 pre-existing failures and no new regressions. Full results and limits:
  [`Docs/audit/BENCHMARKS.md`](Docs/audit/BENCHMARKS.md).

**Audit and verification**
- Baseline audit: [`AUDIT.md`](AUDIT.md) plus detailed reports in [`Docs/audit/`](Docs/audit/).
- Reproducible local Stremio addon fixture and benchmark scripts in [`Docs/audit/fixture/`](Docs/audit/fixture/).
- E2E checked on release build: local addon catalog, details, MP4 playback, 2 audio tracks, 2 embedded
  subtitles (selected and rendered), addon subtitles, tab/player navigation.

## Build (Android)

Requires Android Studio / Android SDK 37.1 and JDK 17+.

```bash
./gradlew :androidApp:assembleFullDebug
./gradlew :androidApp:assembleFullRelease   # per-ABI APKs, R8 enabled
```

Optional local configuration (`local.properties`, gitignored): see [`Docs/BRANDING.md`](Docs/BRANDING.md).

## Known limitations

- Benchmarks were run on an Android emulator (API 36 x86_64); real-device energy measurements and
  Macrobenchmarks are still recommended. CPU/janky-frame results were within emulator noise.
- Regenerating the full baseline profile and narrowing the broad R8 keep rules were intentionally left for a
  follow-up requiring a wider device playback/DRM test matrix; findings are tracked in [`AUDIT.md`](AUDIT.md).
- Some startup work (eager repository initializers, async `VodCache` init and remaining `runBlocking` calls)
  is documented in `AUDIT.md` and not yet changed.

## License

[GNU General Public License v3.0](./LICENSE), inherited from Nuvio Mobile. Upstream copyright and attribution
notices are preserved; see Licenses & attributions in the app.
