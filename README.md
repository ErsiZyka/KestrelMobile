# Kestrel

Kestrel is an independent, performance-focused **Android** fork of
[Nuvio Mobile](https://github.com/NuvioMedia/NuvioMobile), licensed under GPLv3.
It is based on upstream commit `6ae08514` and is not affiliated with or endorsed by Nuvio.

![APK arm64](https://img.shields.io/badge/APK%20arm64-69.13%20MB-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![Release artifacts](https://img.shields.io/badge/Release%20artifacts-207.6%20MB-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![Home PSS](https://img.shields.io/badge/Home%20PSS-78.2%20MB-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![Catalog re-fetches](https://img.shields.io/badge/Catalog%20re--fetches-0-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![Unit tests](https://img.shields.io/badge/Unit%20tests-2%2C942-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![Test failures](https://img.shields.io/badge/Test%20failures-7%20%E2%86%92%206-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![Perf tasks](https://img.shields.io/badge/Astra%20perf%20tasks-9%20done-FF5A5F?style=for-the-badge&labelColor=0B0C0E)
![License](https://img.shields.io/badge/License-GPLv3-FF5A5F?style=for-the-badge&labelColor=0B0C0E)

## Download (Android)

Latest preview: **[v1.1.0-beta.8-kestrel.5](https://github.com/ErsiZyka/KestrelMobile/releases/tag/v1.1.0-beta.8-kestrel.5)**
(versionCode 170)

- **Most phones (arm64-v8a):** [Kestrel-1.1.0-beta.8-kestrel.5-arm64-v8a.apk](https://github.com/ErsiZyka/KestrelMobile/releases/download/v1.1.0-beta.8-kestrel.5/Kestrel-1.1.0-beta.8-kestrel.5-arm64-v8a.apk)
- 32-bit ARM: [armeabi-v7a APK](https://github.com/ErsiZyka/KestrelMobile/releases/download/v1.1.0-beta.8-kestrel.5/Kestrel-1.1.0-beta.8-kestrel.5-armeabi-v7a.apk)
- Emulator x86_64: [x86_64 APK](https://github.com/ErsiZyka/KestrelMobile/releases/download/v1.1.0-beta.8-kestrel.5/Kestrel-1.1.0-beta.8-kestrel.5-x86_64.apk)
- Checksums: [SHA256SUMS.txt](https://github.com/ErsiZyka/KestrelMobile/releases/download/v1.1.0-beta.8-kestrel.5/SHA256SUMS.txt)

Open the APK link on the phone, allow "Install unknown apps" for the browser/Files app, then install.
Package id `app.kestrel.mobile` installs alongside official Nuvio and updates over previous Kestrel previews
(same local signing key). All releases: [Releases](https://github.com/ErsiZyka/KestrelMobile/releases).

## Performance at a glance

Measured head-to-head on the same Android emulator (API 36 x86_64, 1080×2400, 6 GB RAM) with the
local Stremio addon fixture (`Docs/audit/fixture/`): upstream Nuvio release vs Kestrel release, same
profile/data, PSS after explicit GC. Full method, raw runs and limits in
[`Docs/audit/BENCHMARKS.md`](Docs/audit/BENCHMARKS.md).

| Metric | Before (Nuvio) | After (Kestrel) | Delta |
|---|---:|---:|---:|
| APK release arm64-v8a | 69.43 MB | **69.13 MB** | −0.30 MB (−0.4%) |
| All release artifacts | 281.0 MB (4 APKs) | **207.6 MB (3 APKs)** | **−73.4 MB (−26.1%)** |
| APK debug universal | 253.51 MB | **253.15 MB** | −0.36 MB |
| Home PSS after GC | 81.3 MB | **78.2 MB** | **−3.1 MB (−3.8%)** |
| Cold start median (emulator, noisy) | ~630 ms | **~563 ms** | ~−10% |
| Duplicate catalog requests in scripted flow | 1 | **0** | **−100%** |
| Unit tests (`testAndroidHostTest`) | 2,938 / 7 pre-existing failures | **2,942 / 6** | **−1 pre-existing failure fixed, 0 new regressions** (+4 tests) |

### Hot-path optimizations (code-level before → after)

| Area | Before | After |
|---|---|---|
| Player root UI snapshot reads | raw `playbackSnapshot` read every 250 ms → full player subtree recomposed 4×/s | deferred to leaf scopes; root no longer subscribes |
| Skip-interval effect | restarted every 250 ms on raw `positionMs` | keyed on derived whole-second bucket (≤1 restart/s) |
| libmpv snapshot storm | snapshot dispatched on every `time-pos` event + 250 ms ticker | event dispatch removed; ticker only while not paused |
| ExoPlayer load control | 50 s min / 50 s max, no byte cap | 15 s / 45 s + **64 MB** byte cap |
| libmpv demux cache | 64 MB forward + 64 MB back (≈128 MB) | **48 MB + 16 MB**; film-grain `auto` instead of `cpu` |
| Now-playing artwork | 4 full-size bitmap copies (~16 MB per session) | **1 shared bitmap** (~4 MB) |
| Subtitle cache | wiped + sequential re-download every external-player launch | reused per URL, parallel 4, 16 MB/file + 64 MB/128-file cap |
| Catalog & addon network | re-fetch on reopen/navigation; unbounded manifest refresh burst | **120 s TTL catalog cache** with `forceRefresh` bypass; **max 3** concurrent manifest refreshes |
| Coil image loading | global crossfade, default caches, no Ktor Coil timeouts | crossfade off, **15% memory / 128 MB disk**, 30/10/20 s timeouts |
| Card style/depth state | 2 `collectAsState` collectors per poster card | 1 shared subscription via `CompositionLocal` |
| Startup work | locale applied multiple times, eager download-state scan | locale applied once if changed, `AndroidDownloadStore` lazy |
| Release packaging | `largeHeap=true`, native `FULL` debug symbols, 4 ABIs incl. `x86` | `largeHeap` removed (verified with real playback), symbols `NONE`, **3 ABIs** |
| Dependency cleanup | unused Gson pin + stale OkHttp/annotation pins | Gson removed, OkHttp 5.3.2 / annotation 1.4.1 aligned; Guava & RecyclerView kept (required by Media3) |

> Scope note: structural hot-path fixes are verified by code/tests and E2E playback; emulator CPU and
> janky-frame differences were within noise, and real-device energy/Macrobenchmark measurements are still
> recommended. The release-profile regeneration and broader R8 keep-rule narrowing are tracked in
> [`AUDIT.md`](AUDIT.md).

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

**Nuvio account and backend compatibility**
- The official Nuvio backend (`https://api.nuvio.tv`) is enabled by default using the public Supabase
  publishable/anon key returned by `https://api.nuvio.tv/.well-known/nuvio`, so **Nuvio accounts (email/password
  and link sign-in), library/watch-progress sync, avatars, member features, Watch Party and custom
  Nuvio-compatible self-hosted servers** work as upstream. Branding stays Kestrel.
- Because it is configured, the auth screen shows the normal Sign In / Sign Up / Sign In with Link flow plus
  "Continue Without Account" for local-only use. Local profiles, addons and media servers work with or without
  an account.
- The public key is not a secret and is safe to ship in the client; override the backend or blank it to run
  fully local-only via `local.properties` (`KESTREL_SUPABASE_URL`, `KESTREL_SUPABASE_ANON_KEY`), see
  [`Docs/BRANDING.md`](Docs/BRANDING.md). `nuvio.tv` links for link sign-in, terms, privacy, FAQ and party
  invites are restored for compatibility.
- The **updater remains disabled** (it will never auto-download upstream Nuvio APKs); configure
  `githubOwner`/`githubRepo` for your own repository to enable it. Community/donations pages stay disabled.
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
- Measured results are summarized in [Performance at a glance](#performance-at-a-glance) and detailed in
  [`Docs/audit/BENCHMARKS.md`](Docs/audit/BENCHMARKS.md).

**Audit and verification**
- Baseline audit: [`AUDIT.md`](AUDIT.md) plus detailed reports in [`Docs/audit/`](Docs/audit/).
- Reproducible local Stremio addon fixture and benchmark scripts in [`Docs/audit/fixture/`](Docs/audit/fixture/).
- E2E checked on release build: local addon catalog, details, MP4 playback, 2 audio tracks, 2 embedded
  subtitles (selected and rendered), addon subtitles, tab/player navigation.

## Cinematic UI & motion (kestrel.3)

![Kestrel Cinematic home](Docs/audit/screenshots/kestrel_cinematic_home_release.png)

- **Charcoal + Kestrel coral by default**: near-black `#0B0B0F` surfaces, `#16161A`/`#1F1F24` layers,
  coral `#FF5A5F` accent (default theme), bolder display typography.
- **Full-bleed billboard hero**: edge-to-edge backdrop, top + bottom cinematic scrims, left-aligned logo/title/meta,
  white rectangular Details CTA, thin coral pager bars with accessibility semantics. Removed the per-image
  saliency/Dijkstra backdrop-focus analysis from Home and Details heroes (startup/detail CPU win).
- **Solid Netflix-style bottom bar**: equal icon+label tabs on charcoal with a GPU-animated coral indicator
  (scale/alpha), 48dp touch areas; jelly/glow/haze blur are no longer the default phone navigation
  (still selectable in Appearance if desired).
- **Rows and cards**: compact bold row headers, transparent chevron, refined 13sp/11sp title and detail lines,
  GPU press-scale (0.96 spring) on poster cards shared with the existing lift/zoom interaction.
- **Details & auth**: left-aligned details hero with rectangular 8dp Play CTA and rounded-square action buttons;
  auth fields/buttons use matching 8dp corners and improved muted-text contrast.
- **Motion guardrails**: no new dependencies, no blur/haze in the default path, animations use
  `graphicsLayer` scale/alpha or short `animateFloatAsState`/spring (Compose motion scale respected).
- UI review and fixes by GPT-6.3 Astra low thinking are recorded in
  [`Docs/audit/ui-astra-review.md`](Docs/audit/ui-astra-review.md).

Screenshots: [`home`](Docs/audit/screenshots/kestrel_cinematic_home_release.png),
[`details`](Docs/audit/screenshots/kestrel_cinematic_details.png),
[`streams`](Docs/audit/screenshots/kestrel_cinematic_streams.png),
[`Customize Home`](Docs/audit/screenshots/kestrel_customize_home.png),
[`Settings`](Docs/audit/screenshots/kestrel_profile_settings_entry.png),
[`auth`](Docs/audit/screenshots/kestrel_cinematic_auth.png).

### Battery, memory & freeze hardening (kestrel.5)

Reviewed and task-assigned by **GPT-6.3 Astra medium** ([full review + acceptance criteria](Docs/audit/astra-perf-review.md):
9 P1 + 9 P2). **9 tasks completed** (6 P1 + 3 P2): PERF-02, 04, 06, 07, 08, 09, 11, 12, 16. The remaining 9
(PERF-01, 03, 05, 10, 13, 14, 15, 17, 18) are deferred with documented acceptance criteria.

| Area | Before | After | Result |
|---|---|---|---|
| Audio focus / background playback | Transient focus-gain could restart ExoPlayer/libmpv after a lifecycle background pause or explicit pause | Pending auto-resume invalidated on lifecycle stop, user/now-playing pause, source/pause changes and dispose (both engines) | No unintended audio, decoder or network wakeups |
| Notification artwork | Whole response in memory + full-resolution decode (a 4K image ≈ 32 MB of pixels) | **8 MB** encoded cap, **6 s** timeout, sampled decode **≤1024 px**, text-only fallback | Bounded notification-worker memory |
| TMDB & Details metadata | Unbounded process-lifetime maps accumulating every page | Thread-safe **LRU**: enrichment 128, episodes/entities/people/rails 32–48, Details **24** entries | Retained heap plateaus during long browsing |
| Network probes | Race on admission, delayed refresh survives background, no freshness window | Atomic serialized admission, **20 s** freshness window, foreground delay cancelled in background | Fewer duplicate probes / radio wakeups |
| Membership verification | 15-minute loop while process alive, any visibility | Runs **only while foreground** | No background verification requests |
| VOD cache init | SQLite cache + directory scan inside Compose composition | Lazy creation on the player loader thread (`obtainCachedFactory`) | Removes main-thread disk stall at player open |
| Download progress | Full collection JSON + SharedPreferences rewritten every ~1 s tick | Persist throttled to **2 s** + no-op mutations skipped; per-transfer store remains authoritative | Less main-thread allocation/write churn |
| Subtitle cache | Same language/name tracks collided; private `file:` fallback handed to external players | Source-hash filenames, unique temp + locked replace, recency refresh, protected pruning, **no private `file:` URIs** | Correct concurrent subtitles + safe external handoff |
| Subtitle font picker | Disk read/remove on main; rename failure crashed | IO load/remove, backup/restore index replacement, recoverable error message | No UI stall; **fixed `SubtitleFontImportTest`** |

**Verification:** full host suite **2,942 tests** (2,939 after the changes + 3 new `BoundedLruCacheTest`),
**6 pre-existing failures** (down from 7; the 6 remaining are download-persistence/subtitle host fixtures on
Windows/Robolectric), **0 new regressions**. Release playback re-verified with the fixture (ExoPlayer READY,
2 audio + 2 subtitles, first track playing). New code adds no dependencies.

### Home customization, Settings & Sources (kestrel.4)

- **Customize Home**: a tune button in the hero (and a prominent "Customize Home" entry in Settings) opens
  a combined cinematic editor: hero on/off, catalog type suffix, hide unreleased, hero catalog picker (max 2),
  show/hide and reorder catalogs/collections with drag handles, tap-to-rename custom titles, follow addons
  order and reset to defaults. All existing persistence/sync is preserved.
- **Settings redesign**: shared settings primitives restyled to charcoal grouped panels with coral icon tiles,
  inset dividers, stronger section labels and a cleaner search/header — every settings page inherits it.
- **Movie details redesign**: shorter cinematic hero, theme-accented coral Play/Resume CTA, grouped meta chips,
  cleaner section headers, cast spacing, season/episode surfaces and related rails.
- **Sources organization**: stream filter chips now show live counts (also in the player), provider/group headers
  show logo + count, the first playable row of each group gets a subtle accent outline (not a quality score),
  and stream cards use opaque themed surfaces with clearer descriptions and cached-service labels. Existing
  ordering, filtering, autoplay, long-press/download/server actions and player scroll-to-current are unchanged.
- UI implementation and review by GPT-6.3 Astra low thinking: [`astra-home-settings.md`](Docs/audit/astra-home-settings.md),
  [`astra-details-streams.md`](Docs/audit/astra-details-streams.md).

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
- Deferred freeze/startup tasks (async local-media sniffing, nonblocking download service callbacks, unified
  async profile preload, remaining UI `runBlocking` calls, deferred notification channels and others) are listed
  with acceptance criteria in [`Docs/audit/astra-perf-review.md`](Docs/audit/astra-perf-review.md) and
  [`AUDIT.md`](AUDIT.md).

## License

[GNU General Public License v3.0](./LICENSE), inherited from Nuvio Mobile. Upstream copyright and attribution
notices are preserved; see Licenses & attributions in the app.
