# NuvioMobile — Player / Network / Cache / Image / Background-Work Performance Audit

Scope: Android player lifecycle & decoding, UI state-update frequency, buffers/load control, network/OkHttp/Coil caching, catalog/addon request dedupe, image loading, coroutine scopes and background workers.
Method: static inspection of the named sources (no device profiler available in this environment). "Expected impact" figures are derived from the code paths and constants; where an impact is inferred it is marked *(expected)*.

Severity scale: **P0** = crash/data-loss/OOM in normal use · **P1** = sustained hot-path jank / major redundant work on every playback or screen open · **P2** = measurable extra CPU/memory/network per session or per screen · **P3** = minor / opt-in / low-frequency.

---

## Summary of findings

| # | Sev | Area | File:line | One-line problem |
|---|-----|------|-----------|------------------|
| 1 | P1 | Player UI recomposition | `PlayerScreenRuntimeUi.kt:58,110,128,136` | Raw `playbackSnapshot` read at the top of the whole player UI → entire subtree recomposes 4×/s |
| 2 | P1 | Player effects churn | `PlayerScreenRuntimeEffects.kt:710-745` | `LaunchedEffect` keyed on raw `playbackSnapshot.positionMs` restarts 4×/s for the whole playback |
| 3 | P2 | mpv snapshot storm | `PlayerEngine.android.kt:1597-1602,1808-1816,2283-2296` | Each `time-pos`/buffering event launches a Main coroutine + blocking property-read snapshot on the single mpv thread, on top of a 250 ms ticker |
| 4 | P2 | Exo snapshot loop | `PlayerEngine.android.kt:1390-1396` | Unconditional 250 ms snapshot loop runs even when paused / ended / backgrounded |
| 5 | P2 | Catalog/home requests | `HomeRepository.kt:50-163,195-262`; `CatalogRepository.kt:36-54,126-165`; `CatalogData.kt:32-70` | No in-memory catalog cache; every refresh/navigation re-requests all catalogs; OkHttp cache only helps if the addon sends cache headers |
| 6 | P2 | Exo load control / buffers | `NuvioExoPlayerPerformanceHelper.kt:88-104,157-207`; `PlaybackBufferSettings.kt:13-18` | Default path uses 50 s min/50 s max with no byte cap; custom heap path allows 100 MB target on the Java heap |
| 7 | P2 | VOD cache init on main | `VodCache.kt:119-175`; `PlayerEngine.android.kt:411-432` | `SimpleCache`/DB creation and stale-folder disk scan happen synchronously inside composition |
| 8 | P2 | Now-playing artwork | `PlayerNowPlayingController.android.kt:300-322,463-497` | Raw `HttpURLConnection` download (bypasses Coil cache), 4 full-size bitmaps (~16 MB) retained per session |
| 9 | P2 | Subtitle cache | `SubtitleFileCache.kt:52-106` | Clears entire cache then re-downloads every subtitle sequentially on every external-player launch; no reuse, no size cap |
| 10 | P2 | mpv demux cache | `PlayerEngine.android.kt:2064-2065,2811-2812` | `demuxer-max-bytes` and `demuxer-max-back-bytes` both 64 MB → up to ~128 MB cache per file |
| 11 | P3 | Coil config | `NuvioApplication.kt:30-58`; `App.kt:73-96` | Global `crossfade(true)` on every image (including dense poster grids); no explicit memory/disk cache sizing; Coil Ktor client has no timeouts |
| 12 | P3 | Hero images | `HomeHeroSection.kt:140-260` | Up to 3 full-screen hero banners decoded with `ContentScale.Crop` and rotated every 8 s |
| 13 | P3 | Blur in scrolling row | `HomeContinueWatchingSection.kt:745,1080,1196` | `Modifier.blur(18.dp)` per artwork card (opt-in setting) |
| 14 | P3 | runBlocking | `PlayerEngine.android.kt:786,2759-2760,3268`; `DownloadsLiveStatusPlatform.android.kt:137,171,192-206` | `runBlocking { getString(...) }` on player error listener (main), mpv track extraction thread, and per-second download notification rebuild |
| 15 | P3 | Addon refresh bursts | `AddonRepository.kt:74-96,317-328`; `AddonHttpClient.kt:3-14` | Startup/`refreshAll` fires all manifest refreshes in parallel; `refreshAll` forces `Cache-Control: no-cache` for every addon |
| 16 | P3 | Notification artwork | `EpisodeReleaseNotificationPlatform.android.kt:228-233` | Full-resolution backdrop downloaded and decoded without sampling/size cap |
| 17 | P3 | App-lifetime scopes | `HomeRepository.kt:38`; `CatalogRepository.kt:28`; `AddonRepository.kt:57`; `CatalogData.kt:34`; `VodCache.kt:41`; `AndroidDownloadScheduler.kt:44`; `DownloadsPlatformDownloader.android.kt:19` | Scopes never cancelled; duplicate-fetch scope outlives cancelled callers |
| 18 | P3 | ExoPlayer rebuild for ASS | `PlayerEngine.android.kt:479,970-1003` | Selecting an ASS track under `VIDEO_EFFECT` mode tears down and rebuilds ExoPlayer mid-playback (second prepare) |
| 19 | P3 | mpv film grain | `PlayerEngine.android.kt:2068` | `vd-lavc-film-grain=cpu` forces CPU film-grain processing |

---

## Detailed findings

### 1. Entire player UI subtree recomposes at 4 Hz (P1)

- **File:line:** `composeApp/src/commonMain/kotlin/com/nuvio/app/features/player/PlayerScreenRuntimeUi.kt:58,110,128,136`
- **Problem:** `PlayerScreenRuntime` is a state-holder class whose `playbackSnapshot` is a `mutableStateOf` written every 250 ms by the engine (`PlayerEngine.android.kt:651-655,1390-1396`). `RenderPlayerRuntimeUi` reads it **directly** at the top of the composable:

```kotlin
// PlayerScreenRuntimeUi.kt:58
val displayedPositionMs = scrubbingPositionMs ?: playbackSnapshot.positionMs
// :110
val bufferedAheadMs = (playbackSnapshot.bufferedPositionMs - playbackSnapshot.positionMs)
// :128 / :136
val bufferedSeconds = ((playbackSnapshot.bufferedPositionMs - playbackSnapshot.positionMs) / 1000L)
```

Reading a snapshot state in `RenderPlayerRuntimeUi` subscribes the **entire** player UI scope. The dedicated guards in `PlayerScreenContent.kt:73-88` and `PlayerScreenRuntimeEffects.kt:489-503` do not help here because this read happens *after* them, in the UI root. Every 250 ms while playing:
- `RenderPlayerRuntimeUi` re-executes, recomputing `bufferedAheadMs`, `p2pInitialLoadingProgress`, `p2pRebuffer*`, `videoModifier`, `gestureCallbacks`, and all lambdas;
- `RenderPlayerControls(displayedPositionMs = ...)`, `RenderPlaybackOverlays(playbackSnapshot = playbackSnapshot)`, `RenderPlayerModals(displayedPositionMs)`, `RenderPlayerParty(...)` and the `PlatformPlayerSurface(...)` call site are re-invoked even when controls/overlays are invisible;
- `PlatformPlayerSurface` receives a freshly evaluated parameter set (new modifier expression, new `onSnapshot`/`onError`/`onControllerReady` lambdas unless Compose memoizes all of them).
- **Expected impact:** *(expected)* 4 full recomposition passes per second for the duration of playback (a 2 h movie ≈ 28,800 UI passes), each over the whole overlay/controls tree, plus repeated `AndroidView.update` work if the child is not skipped. This is the single largest avoidable UI hot-path cost in the player and competes with decoder/render work on the main thread.
- **Minimal fix:** Do not read `playbackSnapshot` in `RenderPlayerRuntimeUi`. Create coarse derived states (like `PlayerSnapshotSignals` in `PlayerScreenRuntimeEffects.kt:489`) or, better, pass position/buffering as lambdas (`positionMs: () -> Long`) and read them only inside the leaf composables that draw the timeline/time text. Keep `RenderParty`/`RenderPlayerModals`/`PlatformPlayerSurface` in composables that never read the 4 Hz snapshot. For overlays, gate on `snapshotSignals.isPlaying/isLoading/positionSeconds` instead of the raw snapshot.

### 2. `LaunchedEffect` restarts 4×/s on raw `positionMs` (P1)

- **File:line:** `composeApp/src/commonMain/kotlin/com/nuvio/app/features/player/PlayerScreenRuntimeEffects.kt:710-745`
- **Problem:** The skip-interval effect is keyed on the raw position:

```kotlin
// PlayerScreenRuntimeEffects.kt:710-714
LaunchedEffect(
    playbackSnapshot.positionMs, playbackSnapshot.durationMs, playbackSnapshot.isPlaying, skipIntervals,
    playerSettingsUiState.autoSkipSegmentTypes,
    playerSettingsUiState.skipIntroEnabled, isScrubbingTimeline, initialSeekApplied,
    lastManualSkipSeekPositions,
) {
    ...
    val positionSec = playbackSnapshot.positionMs / 1000.0
```

This directly contradicts the comment at `PlayerScreenRuntimeEffects.kt:555-556` ("restarting it that often steals time from the decoder"). The effect is cancelled and relaunched every 250 ms during playback; each restart executes `recomputeChapterSkipIntervalsIfNeeded()`, scans `skipIntervals`, adds to `autoSkippedIntervals`, and can write `activeSkipInterval` / `skipIntervalDismissed` state.
- **Expected impact:** *(expected)* 4 coroutine cancels+launches per second for the entire playback; repeated list scans and state writes on the main dispatcher; unnecessary recompositions of skip-button UI when derived values are equal.
- **Minimal fix:** Key on `snapshotSignals.positionSeconds` (already computed in `BindPlayerUiVisibilityEffects`, export it or compute a second `derivedStateOf` here) instead of raw `positionMs`; the skip logic already works in fractional seconds (`positionSec`).

### 3. libmpv property-event snapshot storm + blocking snapshot reads (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerEngine.android.kt:1597-1602,1808-1816,2283-2296,2313-2350`
- **Problem:** `observeProperties()` (lines 2078-2091) observes `time-pos`, `cache-buffering-state`, `sub-text`, `track-list`, etc. The double handler fires on every `time-pos` update:

```kotlin
// :1597-1602
override fun eventProperty(property: String, value: Double) {
    if (property == "duration" || property == "time-pos" || property == "speed") {
        dispatchSnapshot()
    }
}
```

`dispatchSnapshot()` (lines 1558-1568) launches a coroutine on `Dispatchers.Main.immediate`, then calls `view.snapshot()`, which does `withContext(mpvDispatcher)` and reads ~15 mpv properties synchronously (`readSnapshotNow`, lines 2303-2350). In parallel, `LaunchedEffect(playerViewRef)` runs an unconditional 250 ms loop that calls `view.snapshot()` too (lines 1808-1816).

In addition, `executeMpv` (`MpvSurfaceView.android.kt:51-55`) posts every command as a new coroutine onto a single-thread FIFO executor (`NuvioLibmpv`). Snapshot reads and user commands (seek, pause, subtitle updates) queue on the same thread.
- **Expected impact:** *(expected)* libmpv emits `time-pos` changes at media-update cadence (multiple per second, not per 250 ms), so the event path alone creates several Main coroutines + `mpvDispatcher` round-trips per second; every snapshot post also calls `latestOnSnapshot.value(...)` → drives Finding #1's 4 Hz+ recomposition (faster on mpv than Exo). Bursts (scrubbing, buffering) can queue commands behind repeated snapshots on the single mpv thread, delaying seeks.
- **Minimal fix:** (a) Remove the event-driven `time-pos` snapshot and rely on the 250 ms ticker, or coalesce events (e.g., a `Channel(CONFLATED)` consumer or a 100–250 ms throttle timestamp check) so at most one snapshot is taken per tick; (b) drop the duplicate path — keep one of the ticker / event-driven path, not both; (c) keep `readSnapshotNow` to the fields needed and avoid re-reading `time-pos`/`audio-pts` twice when unchanged.

### 4. ExoPlayer 250 ms snapshot ticker never idles (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerEngine.android.kt:1390-1396`
- **Problem:**

```kotlin
LaunchedEffect(exoPlayer) {
    while (isActive) {
        dispatchExoPlayerSnapshot()
        delay(250L)
    }
}
```

`dispatchExoPlayerSnapshot()` (lines 651-655) builds a `PlayerPlaybackSnapshot`, writes `latestOnSnapshot`, and calls `nowPlayingController.syncPlayback`. The loop runs for the lifetime of the composed player regardless of `isPlaying`, `playbackState`, or app foreground (PiP / background playback keeps the composition alive).
- **Expected impact:** *(expected)* 4 snapshot constructions + state writes/second even when paused for hours; when paused the data class is structurally equal so Compose skips recomposition, but `exoPlayer.currentPosition/duration/videoFormat` still run on the main thread every 250 ms. Low absolute cost, but pure waste; also holds the main looper busy while the device is idle.
- **Minimal fix:** Only tick while active: `while (isActive) { if (exoPlayer.isPlaying || exoPlayer.playbackState == Player.STATE_BUFFERING) dispatch... ; delay(250L) }` or key the loop on `latestPlayWhenReady`/`isPlaying` and dispatch once on transitions (listeners already call `dispatchExoPlayerSnapshot()` on state changes). For mpv, gate the ticker on `isForeground`/playing as well.

### 5. Catalog/addon requests re-fetched on every refresh/navigation (P2)

- **File:line:** `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeRepository.kt:50-163,195-262`; `composeApp/src/commonMain/kotlin/com/nuvio/app/features/catalog/CatalogRepository.kt:36-54,126-165`; `composeApp/src/commonMain/kotlin/com/nuvio/app/features/catalog/CatalogData.kt:32-70`; `composeApp/src/androidMain/kotlin/com/nuvio/app/features/addons/AddonPlatform.android.kt:89-137`
- **Problem:**
  - `HomeRepository.refresh()` seeds `loadedSections` from `cachedSections` but then overwrites each entry by re-running `request.toSection(forceRefresh = force)` for **all** definitions (`HomeRepository.kt:100-125`). `cachedSections` is never served without a network attempt.
  - `CatalogRepository.load()` only early-returns when the *same* `CatalogRequest` is already active with items (`CatalogRepository.kt:36-44`). Navigating catalog A → B → A re-fetches A; there is no in-memory page cache.
  - `CatalogData.deduplicatedHttpGetText` only coalesces **concurrent** identical `(url, forceRefresh)` requests and removes the entry on completion (`CatalogData.kt:37-70`). There is no TTL/memory cache; `forceRefresh` uses a different key so a forced refresh concurrently with a normal load issues two requests for the same URL.
  - The only cross-screen cache is OkHttp's 50 MB `Cache` (`AddonPlatform.android.kt:89-104,134`). OkHttp only caches responses that carry explicit cache directives (`Cache-Control`/`Expires`); addons that omit them are never cached. `forceRefresh` explicitly sends `Cache-Control: no-cache` (`AddonHttpClient.kt:5-11`).
  - Every batch publish in `HomeRepository` calls `publishCurrentState()` which rebuilds all sections and re-applies poster/release filters over every item (`HomeRepository.kt:195-262`).
- **Expected impact:** *(expected)* For a typical home with 6–12 catalogs, each home entry/refresh issues N full catalog GETs (each 18-item/100-item JSON, 50–500 KB); re-opening a previously visited catalog re-downloads the whole page JSON. On uncached addons this is the dominant network/data cost of browsing. `forceRefresh` on reconnect (`HomeScreen.kt:203`) or retry (`HomeScreen.kt:1166,1185`) bypasses HTTP cache for every section at once.
- **Minimal fix:** Add a small in-memory TTL cache keyed by `(url)` in `CatalogData` (e.g. 60–300 s, bypassed by `forceRefresh`) and a page cache keyed by `CatalogRequest` in `CatalogRepository` (mirroring `scrollPositions`), and skip re-fetching `HomeRepository` sections whose `cacheKey` is already in `cachedSections` when `force == false` (serve cached section immediately, optionally revalidate in background). Keep the in-flight dedupe, but key forced vs non-forced requests so a forced refresh can upgrade an in-flight normal request instead of duplicating it.

### 6. ExoPlayer buffer / load-control configuration (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/NuvioExoPlayerPerformanceHelper.kt:88-104,157-207`; `composeApp/src/commonMain/kotlin/com/nuvio/app/features/player/PlaybackBufferSettings.kt:13-18`; defaults `PlayerSettingsRepository.kt:80,199-206`
- **Problem:**
  - Default settings are `bufferEngineEnabled = false`, `exoNativeMemoryEnabled = false`. In that state `buildLoadControl` takes this branch:

```kotlin
// NuvioExoPlayerPerformanceHelper.kt:94-103
if (!enabled) {
    return DefaultLoadControl.Builder()
        .setBackBuffer(PlaybackBufferSettings.DEFAULT_BACK_BUFFER_MS, true)
        .setBufferDurationsMs(
            DefaultLoadControl.DEFAULT_MIN_BUFFER_MS, // 50_000
            50_000,
            DefaultLoadControl.DEFAULT_BUFFER_FOR_PLAYBACK_MS,
            DefaultLoadControl.DEFAULT_BUFFER_FOR_PLAYBACK_AFTER_REBUFFER_MS,
        )
        .build()
}
```

  The app's own defaults (`minBufferMs=15_000`, `maxBufferMs=45_000`, `targetBufferSizeMb=100`, `PlaybackBufferSettings.kt:13-18`) are ignored unless the user enables the custom buffer engine. No `.setTargetBufferBytes(...)` is set in this branch, so the only buffer cap is 50 s of media (on a 20 Mbps 4K stream that is ~125 MB of buffered data; on slow streams it stays time-capped and low-memory streams still fill up to 50 s).
  - When `bufferEngineEnabled = true` and native memory is off, `buildCustomLoadControl` uses `playbackHeapBufferMaxMb()` (`PlatformExoPlayback.android.kt:23-35`: 85 %/65 % of max heap) and the default `targetBufferSizeMb = 100` → up to 100 MB allocated as Java-heap byte arrays (`DefaultAllocator(true, ...)`), i.e. GC pressure on 512 MB-heap devices (`maxHeap < 512` still yields ≥100 MB target).
  - `sanitized()` clamps `targetMb` to `maxTargetMb` but the default 100 MB is never reduced by default.
- **Expected impact:** *(expected)* Higher steady-state memory and slower first-frame on slow links (50 s min buffer) in the default configuration; heap-backed 100 MB buffering under the custom engine increases GC pauses and OOM risk on low-RAM devices.
- **Minimal fix:** In the `!enabled` branch pass the app defaults (`minBufferMs/maxBufferMs/backBuffer` from `bufferSettings` or at least `15_000/45_000`) and add `.setTargetBufferBytes(...)` (e.g. 48–64 MB for heap mode). Cap the heap default `DEFAULT_TARGET_BUFFER_MB` to ~48 MB or scale it from `maxHeap` (`min(100, maxHeap/4)`).

### 7. `VodCache` initialization runs synchronously inside composition (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/VodCache.kt:119-175`; call site `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerEngine.android.kt:411-432`
- **Problem:** `VodCache.wrap(...)` is called inside `remember { ... }` in `ExoPlayerSurface` (line 424). `wrap` → `obtain` takes `synchronized(lock)` and on first use:
  - `appContext.cacheDir.usableSpace` (disk stat) at line 60-64;
  - `moveStaleAside(dir)` (`renameTo`, line 197);
  - `SimpleCache(dir, builtEvictor, database(context))` (line 163) — creates the SQLite `StandaloneDatabaseProvider` and opens/indexes the cache directory;
  - `built.cacheSpace` (line 166) — scans cache spans;
  - `deleteStaleFolders(context)` launches `SimpleCache.delete(...)` on a background scope (fine), but the synchronous constructor/scan blocks the caller.
  This all executes on the composition/main thread during the first playback with VOD cache enabled.
- **Expected impact:** *(expected)* Main-thread disk I/O (cache open + span scan + DB creation) at first playback start; a large existing cache directory can cause a visible hitch/ANR risk at the exact moment playback should start.
- **Minimal fix:** Perform cache creation off the main thread (e.g. `produceState`/`LaunchedEffect(Dispatchers.IO)` populating the factory, or make `VodCache.obtain` asynchronous with a `CompletableDeferred<SimpleCache?>` and have `wrap` use a lazy factory that awaits it). At minimum move `usableSpace` and `SimpleCache` creation behind a background initializer started from `Application`/`MainActivity`.

### 8. Now-playing artwork: uncached duplicate download + 4 full-size bitmaps (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerNowPlayingController.android.kt:300-322,463-497`
- **Problem:**
  - `loadArtwork` downloads with a raw `HttpURLConnection` (`downloadArtwork`, lines 463-489) and decodes to `MAX_ARTWORK_EDGE_PX = 1_024` (line 32), bypassing Coil entirely — the same artwork URL is also fetched by Coil for the player backdrop/logo → duplicate network + decode.
  - After decoding, the controller makes three additional full-size copies:

```kotlin
// :313-316
artworkArt = bitmap
artworkAlbumArt = bitmap?.let(::copyArtwork)
artworkDisplayIcon = bitmap?.let(::copyArtwork)
artworkNotificationIcon = bitmap?.let(::copyArtwork)
```

  `copyArtwork` (line 494-495) allocates a new ARGB_8888 bitmap each. For a 1024×1024 artwork that is ~4 MB each → ~16 MB retained for the whole playback session; old bitmaps on URL change are only dereferenced (not recycled), relying on GC.
- **Expected impact:** *(expected)* +~16 MB of bitmap memory per playback session, one extra full-image download per metadata change, and main-thread `mediaSession.setMetadata` calls carrying 4 large bitmaps.
- **Minimal fix:** Reuse Coil to load the artwork (e.g. `ImageRequest.size(512)` / `allowHardware(false)` via `SingletonImageLoader.get(context).execute`), produce a single bitmap and only downscale copies for the notification/display icon when needed (or reuse the same bitmap for `ALBUM_ART`/`DISPLAY_ICON` since `MediaMetadata` accepts the same object), and `recycle()` superseded bitmaps after `setMetadata` if no longer referenced.

### 9. Subtitle cache fully cleared and re-downloaded, sequentially (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/SubtitleFileCache.kt:52-106`
- **Problem:** `cacheSubtitles` calls `clearCache()` (deletes every cached file) and then downloads **every** supplied subtitle one-by-one (`subtitles.mapNotNull { downloadToCache(...) }`), each `withContext(Dispatchers.IO)` with a default-timeout OkHttp client (lines 16-21: no connect/read timeout override → OkHttp default 10 s each). There is no dedupe by URL, no reuse of already-downloaded files, no size cap on the response (`body.byteStream().copyTo(output)`, line 88), and no parallelism.
- **Expected impact:** *(expected)* For a list of 20+ subtitles (all languages/addon results), N sequential HTTP requests (up to 10 s stall each on dead hosts) before an external player can open; repeated on every external-player launch. Large subtitle files (e.g., multi-MB ASS) are written without limit.
- **Minimal fix:** Keep a content-addressed cache (`sha256(url)` filename) and skip re-download when the file exists with matching length; use `coroutineScope { subtitles.map { async { ... } }.awaitAll() }` with a concurrency limit (e.g. `Semaphore(4)`); set explicit timeouts; only download the subtitle(s) actually selected instead of the full list when known.

### 10. libmpv demuxer cache configured to 2×64 MB (P2)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerEngine.android.kt:2064-2065,2811-2812`
- **Problem:**

```kotlin
// :2064-2065
mpv.setOptionString("demuxer-max-bytes", "${libmpvCacheBytes()}").logIfMpvError("demuxer-max-bytes")
mpv.setOptionString("demuxer-max-back-bytes", "${libmpvCacheBytes()}").logIfMpvError("demuxer-max-back-bytes")
```

with `libmpvCacheBytes()` = 64 MB on API ≥ 27 (line 2811-2812). mpv's `demuxer-max-back-bytes` is the *backward* cache in addition to `demuxer-max-bytes`.
- **Expected impact:** *(expected)* Up to ~128 MB of demuxed media cache per libmpv stream (plus decoder/display buffers), which is heavy for Android memory budgets and competes with the app heap + Coil caches; default mpv back-cache is a fraction of the forward cache.
- **Minimal fix:** Use a much smaller back cache (e.g. 16–24 MB or omit the option so mpv picks its tuned default) and keep forward `demuxer-max-bytes` at 32–64 MB based on device RAM (reuse `getSafeNativeMemoryLimitMb` style logic).

### 11. Coil singleton configuration: global crossfade, no cache sizing, no Ktor timeouts (P3)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/NuvioApplication.kt:29-58`; mirror `composeApp/src/commonMain/kotlin/com/nuvio/app/App.kt:73-96`
- **Problem:**
  - `.crossfade(true)` (line 31) applies a crossfade animation to every image in the app, including 4-up poster grids and continue-watching rows; each crossfade requires an extra animated draw/painter transition during scroll.
  - `.diskCachePolicy(ENABLED)` / `.memoryCachePolicy(ENABLED)` only toggle policies; no `memoryCache { maxSize(...) }` / `diskCache { maxSize(...) }` sizing is configured, so Coil defaults apply while the app also runs a 50 MB OkHttp cache, 64–128 MB mpv demux cache, 100 MB Exo buffer target and VOD cache.
  - The Coil Ktor `HttpClient(OkHttp)` (lines 42-49) configures only `NetworkErrorInterceptor` — no `HttpTimeout`; OkHttp's defaults (10 s) apply, and no `Cache-Control`/header strategy override beyond `CacheControlCacheStrategy`.
- **Expected impact:** *(expected)* Crossfade cost on every grid cell entering composition; memory cache can grow to Coil's default share on top of other large caches; worst-case per-image latency unbounded to OkHttp's 10 s default.
- **Minimal fix:** Set `.crossfade(false)` globally and enable `crossfade` per-request only on hero/detail backdrops; add explicit `.memoryCache { maxSizePercent(...) }` / `.diskCache { maxSizePercent(...) }` (e.g. 15–20 % memory, 2 % disk sized consistently with the VOD caches); add `install(HttpTimeout)` with connect/read timeouts to the Coil Ktor client.

### 12. Hero pager decodes up to 3 full-screen banners and rotates every 8 s (P3)

- **File:line:** `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomeHeroSection.kt:85,140-260`
- **Problem:** `visiblePages` includes current ± 1 (lines 148-155), each composed with a full-size `AsyncImage` (`fillMaxSize`, `ContentScale.Crop`, no `.size()` cap) at lines 226-249. `HERO_AUTO_SCROLL_INTERVAL_MS = 8_000L` (line 85) advances the pager, decoding a new full-screen banner every 8 s. `crossfade(true)` also applies.
- **Expected impact:** *(expected)* 2–3 full-screen bitmaps resident simultaneously (at 1080p × 3–4 bytes/px, ~8–12 MB each) plus a recurring decode every 8 s; memory churn/jank on low-RAM devices while scrolling Home.
- **Minimal fix:** Size hero requests to the hero layout (e.g. `ImageRequest.size(heroWidthPx, heroHeightPx)` or `size(1280)` rather than the raw screen size), preload only the next page, and prefer `.crossfade(false)` for hero layers (the reveal animation already animates alpha).

### 13. `Modifier.blur(18.dp)` on scrolling continue-watching artwork (P3, opt-in)

- **File:line:** `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomeContinueWatchingSection.kt:745,1080,1196`
- **Problem:** When the `blurUnwatchedEpisodes` setting is enabled (default `false`, `MetaScreenSettingsRepository.kt:50`), each card branch applies `Modifier.blur(18.dp)` to a `fillMaxSize()` `AsyncImage` inside the horizontal row. Compose `blur` renders the content into an offscreen layer (RenderEffect on API 31+; emulated/clipped on older APIs).
- **Expected impact:** *(expected)* Extra offscreen render pass per blurred card during row scroll; on API < 31 much heavier; likely frame drops on low-end GPUs when enabled.
- **Minimal fix:** Blur a small pre-scaled bitmap instead of the live composable (e.g. request a downscaled image and apply `Modifier.blur` to a fixed ~96 px box scaled up), or keep `GraphicsLayer` blur only on API 31+ and fall back to a scrim/overlay on older devices.

### 14. `runBlocking` on hot / player threads (P3)

- **File:line:** `PlayerEngine.android.kt:786,2759-2760,3268`; `DownloadsLiveStatusPlatform.android.kt:137,171,192-206`; `AddonPlatform.android.kt:225-228`
- **Problem:**
  - `PlayerEngine.android.kt:786`: `latestOnError.value(runBlocking { error.toDisplayMessage() })` runs in `Player.Listener.onPlayerError`, which ExoPlayer delivers on the application (main) looper. Any first-time Compose resource string load blocks the main thread.
  - `PlayerEngine.android.kt:2759-2760` / `:3268`: `runBlocking { getString(...) }` inside `extractLibmpvTracks`/track-label mapping, executed on the single `mpvDispatcher` thread via `executeMpv`. Blocking the MPV thread on a Compose resource read can stall mpv commands and property callbacks.
  - `DownloadsLiveStatusPlatform.android.kt`: every 1 s download progress notification (`AndroidDownloadScheduler.kt:155-162` throttles to 1 s) rebuilds the notification with `runBlocking { getString(...) }` per call (lines 137, 171, 192-206). Runs on IO, so no main-thread stall, but repeated `runBlocking` allocations per second per active download.
- **Expected impact:** *(expected)* Occasional main-thread/bridge stalls of a few ms on error/track refresh; risk of ANR-like delays if Compose resources are cold or the mpv thread is blocked mid-seek.
- **Minimal fix:** Pre-resolve strings on the main thread (or hold them in state) before entering listener/mpv code; make `extractLibmpvTracks` pure (return language codes/ids) and resolve labels once on the main thread; cache download notification strings once per app/locale instead of calling `getString` per progress tick.

### 15. Addon manifest refresh bursts + `no-cache` (P3)

- **File:line:** `composeApp/src/commonMain/kotlin/com/nuvio/app/features/addons/AddonRepository.kt:74-96,317-328`; `composeApp/src/commonMain/kotlin/com/nuvio/app/features/addons/AddonHttpClient.kt:3-14`
- **Problem:** `initialize()` loops over all enabled addons calling `refreshAddon(manifestUrl)` (no concurrency limit), and `refreshAll()` does the same with `forceRefresh = true`. `fetchAddonResponseText(forceRefresh = true)` sends `Cache-Control: no-cache`, forcing full manifest revalidation for every addon at once. Each refresh is a separate coroutine on `Dispatchers.Default`; `activeRefreshJobs` only dedupes per manifestUrl.
- **Expected impact:** *(expected)* Burst of N parallel HTTPS requests at startup/pull-to-refresh; bypasses the 50 MB OkHttp cache for all manifests on `refreshAll`.
- **Minimal fix:** Limit manifest refreshes with a `Semaphore(3-4)`; debounce `refreshAll`; for `refreshAll` rely on normal conditional requests (ETag/`If-None-Match`) instead of `Cache-Control: no-cache` so 304s are served from cache.

### 16. Episode-release notification backdrop decoded at full resolution (P3)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/notifications/EpisodeReleaseNotificationPlatform.android.kt:228-233`
- **Problem:**

```kotlin
val bytes: ByteArray = httpClient.get(imageUrl).body()
BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
```

The Ktor client (lines 58-67) has no response-size cap; the bitmap is decoded at full resolution and passed to `BigPictureStyle`, one WorkManager job per notification. No sampling (`inSampleSize`) and no reuse of Coil.
- **Expected impact:** *(expected)* On a multi-notification morning each worker downloads and decodes a full-res backdrop (e.g. 2000×3000 JPEG → ~24 MB bitmap) → memory spike/possible OOM in the worker process; no bitmap footprint reduction for a notification thumbnail.
- **Minimal fix:** Read bytes with a max cap (as done in `AddonPlatform.android.kt:readAtMostBytes`), decode bounds first and use `inSampleSize` to cap the edge at ~1024 px (same helper pattern as `PlayerNowPlayingController.android.kt:504-521`), or load via Coil with `.size(...)`.

### 17. App-lifetime coroutine scopes / outliving requests (P3)

- **File:line:** `HomeRepository.kt:38`; `CatalogRepository.kt:28`; `AddonRepository.kt:57`; `CatalogData.kt:34`; `VodCache.kt:41`; `AndroidDownloadScheduler.kt:44`; `DownloadsPlatformDownloader.android.kt:19`
- **Problem:** All these are object-level `CoroutineScope(SupervisorJob() + ...)` scopes that are never cancelled (only individual jobs are). Most are intentionally app-lifetime singletons. The notable case is `CatalogData.inflightRequestScope` (`CatalogData.kt:34`): the deduplicated HTTP fetch is launched in this scope, not the caller's, so when a screen/caller is cancelled or `CatalogRepository.clear()` runs, the HTTP call and parse continue to completion and the result is delivered only to a possibly-cancelled `await()` (the `finally` cleans the map). This is the intended dedupe trade-off, but a cancelled home refresh or catalog switch can keep several in-flight fetches alive.
- **Expected impact:** Low; mostly harmless app-lifetime scopes, plus retained in-flight network work after navigation (~a few requests).
- **Minimal fix:** Document/keep app-scope singletons; in `CatalogData` consider cancelling the shared fetch when all waiting callers are gone (track waiter count) or at least ensure `forceRefresh`/large stale jobs are bounded.

### 18. ExoPlayer rebuild when an ASS track is auto-selected in `VIDEO_EFFECT` mode (P3, non-default mode)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerEngine.android.kt:461-479,970-1003`
- **Problem:** `videoEffectsNeeded` is a key of the `exoPlayer = remember(...)` block (line 479). When `useLibass && libassRenderMode != "OVERLAY"` (default mode is `"OVERLAY"`, `PlayerSettingsRepository.kt:115`) and a selected ASS track appears in `onTracksChanged`, the listener sets `videoEffectsNeeded = true` (line 1003). The remember key changes → a new ExoPlayer is built, old player released at `DisposableEffect` onDispose (line 1053-1056), and `LaunchedEffect(exoPlayer, ...)` re-prepares at `fallbackStartPositionMs` (lines 681-708). With `libassRenderMode` set to `VIDEO_EFFECT` by the user, every ASS-subtitled stream therefore does a playable prepare, track discovery, teardown, decoder re-init and second prepare.
- **Expected impact:** *(expected)* Double startup latency, second network open/buffer for streams whose selected subtitle is ASS when the non-default `VIDEO_EFFECT` mode is enabled.
- **Minimal fix:** Defer `videoEffectsNeeded` activation to before `prepare()` when subtitles are known from the media item (use the configured subtitle MIME/ASS startup list), or attach the video effect to the existing player/renderer instead of recreating the player; as a stopgap keep the default `OVERLAY` mode documented as the fast path.

### 19. mpv forces CPU film-grain processing (P3)

- **File:line:** `composeApp/src/androidMain/kotlin/com/nuvio/app/features/player/PlayerEngine.android.kt:2068`
- **Problem:** `mpv.setOptionString("vd-lavc-film-grain", "cpu")` forces FFmpeg's CPU film-grain synthesis path instead of letting mpv/hardware choose. This only affects streams carrying film-grain side data (AV1/HEVC grain) under software decode, but it trades GPU work for CPU work.
- **Expected impact:** *(expected)* Higher CPU usage / dropped frames on film-grain streams decoded in software.
- **Minimal fix:** Set `"auto"` (mpv default) and only fall back to `"cpu"` if the configured hardware/GPU path is known broken on the device.

---

## Verified OK (coverage notes — no finding)

- **ExoPlayer lifecycle:** `exoPlayer` created via `remember` (PlayerEngine.android.kt:461-635); `Player.Listener` added at :1010 and removed at :1026; `AnalyticsListener` added :1022/removed; player released in `DisposableEffect` onDispose via `exoPlayer.releaseWithAssSupportCompat()` (:1053-1056); `nowPlayingController.release()` (:665), `audioFocus.abandon()` (:678), `subtitleSelectionJob?.cancel()` (:1030). No listener/player leak found.
- **libmpv lifecycle:** `NuvioLibmpvView.releaseMpv()` closes mpv and the single-thread dispatcher (`MpvSurfaceView.android.kt:88-97`), invoked from `AndroidView(onRelease)` (PlayerEngine.android.kt:1952-1955); `released` guards all `executeMpv`/snapshot paths. No leak found beyond the snapshot-churn finding.
- **Now-playing controller/service:** `AndroidNowPlayingActionDispatcher` holds a `WeakReference`; `release()` unregisters, releases `MediaSession`, shuts down `artworkExecutor` (PlayerNowPlayingController.android.kt:165-173). `PlayerNowPlayingService` uses a single-thread daemon executor + `ConflatedTaskDispatcher`; `onDestroy` stops foreground. `publishPlaybackState` only updates when ≥1 s position delta or state changes (lines 237-250). OK.
- **Playback networking:** `PlayerPlaybackNetworking.playbackHttpClient` is lazy and shared; per-source `newBuilder()` shares connection pool; timeouts 15 s; UA fallback host cache bounded at 64 (PlayerPlaybackNetworking.kt:62-116,38-42). OK.
- **Addon HTTP client:** 50 MB OkHttp cache installed in `MainActivity.onCreate` before UI (MainActivity.kt:102), `IPv4FirstDns`, explicit timeouts (AddonPlatform.android.kt:89-137). OK (cache utility caveat in Finding #5).
- **Coil:** disk + memory cache enabled, `CustomPosterFallbackInterceptor`/Plex/Silo interceptors are suspend and non-blocking (no synchronous network in them), `ArtworkBackdrop` decode+blur runs on `Dispatchers.Default` (ArtworkBackdrop.kt:61-78). OK.
- **Player state guards:** `PlayerScreenContent.kt:73-88` and `PlayerScreenRuntimeEffects.kt:489-503,555-575` correctly use `derivedStateOf` for several effects; the progress/scrobble effect is keyed on whole seconds (`positionSeconds`). Findings #1/#2 are the remaining raw reads.
- **Downloads / WorkManager:** `DownloadsTransferWorker`/`DownloadsTransferJobService` constrained to network, progress throttled to 1 s or completion (`AndroidDownloadScheduler.kt:153-162`), per-file `Mutex`, scheduler scopes cleaned on service destroy; JobService `onStopJob` cancels the run. No unbounded polling found.
- **Episode release WorkManager:** one unique `OneTimeWorkRequest` per `requestId` with `ExistingWorkPolicy.REPLACE`, date-based delays (no periodic polling) (EpisodeReleaseNotificationPlatform.android.kt:166-191). OK.
- **VOD cache:** `SimpleCache` LRU + custom playhead trim, `FLAG_IGNORE_CACHE_ON_ERROR`, 8 MB fragments, bounded stale-folder cleanup (`VodCache.kt:20-24,108-180,252-278`). Init-thread caveat in Finding #7.
- **Catalog dedupe:** concurrent identical requests are coalesced via `inflightMutex`/`CompletableDeferred` (`CatalogData.kt:37-70`). OK for in-flight duplicates; cross-session cache gap in Finding #5.
- **AudioSpotSampler / AudioSubtitleSyncController:** opt-in (auto-sync enabled setting); sampling bounded by byte/time budgets, worker connections capped, `runBlocking` only inside dedicated pool threads in the sync controller. No default-path finding.
- **Focus/notifications:** `PlayerAudioFocus` abandoned on dispose; `PlayerPictureInPictureManager` callbacks unregistered on dispose (PlayerEngine.android.kt:1023-1033). OK.

---

## Suggested priority order

1. Findings #1 and #2 (4 Hz full-UI recomposition + 4 Hz effect restart) — largest sustained player-time cost, small localized changes.
2. Finding #3 and #4 (mpv snapshot storm / idle Exo ticker).
3. Finding #5 (catalog/home in-memory caching + skip cached home sections) — largest network/data win.
4. Findings #6, #7, #10 (buffers/memory/main-thread cache init).
5. Findings #8, #9 (artwork/subtitle duplicate downloads & memory).
6. Remaining P3 cleanups (Coil config, runBlocking, blur, hero sizing, notification backdrop, refresh bursts).
