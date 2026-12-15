# NuvioMobile — Performance Audit: Startup, Compose Recomposition, State Flows, Memory

Scope: Android/Multiplatform Compose app (`composeApp` + `androidApp`). Findings are based on static inspection of the current tree (HEAD `6ae08514`). Every finding cites exact files/lines and quotes the relevant code. Severity is my assessment of user-visible impact (P0 = first-frame/cold-start or ANR-level, P1 = frequent jank / large recomposition / real memory cost, P2 = measurable waste on normal paths, P3 = cleanup).

No builds/tests were run for this audit (read-only audit; no code changes).

---

## Summary of the hot path at launch

```
Application (NuvioApplication) -> Coil ImageLoader factory (lazy on first image)
MainActivity.onCreate():
  installSplashScreen / enableEdgeToEdge
  ThemeSettingsStorage.initialize()        <- reads prefs + AppCompatDelegate.setApplicationLocales (BEFORE super.onCreate)
  AppIconPlatform.initialize()             <- 7 PackageManager binder calls (BEFORE super.onCreate)
  SentrySettingsStorage.initialize() / SentryInitializer.start()
  super.onCreate()
  60+ *.initialize(applicationContext)     <- 63 getSharedPreferences() + AsrModel stats + OkHttp Cache + AndroidDownloadStore.load() (lists dir + JSON decodes all transfer files)
  setContent { AppEnvironment -> AppGate -> MainAppContent -> HomeScreen }
First composition:
  AppEnvironment -> ThemeSettingsRepository.ensureLoaded() -> JSON decode + setApplicationLocales AGAIN
  MainAppContent -> ~10 `remember { Repo.ensureLoaded() }` -> synchronous SharedPreferences + JSON decode on main thread
  ProfileSettingsSync.startObserving() -> ensureRepositoriesLoaded() -> 15 repos loaded synchronously on main thread
  AppGate LaunchedEffect(Unit) on Main: ProfileRepository.loadCachedProfiles() (JSON decode), AvatarRepository.fetchAvatars() (prefs + JSON)
  ProfileRepository.selectProfile() -> 35 onProfileChanged() reloads on main thread
  HomeScreen first composition: HomeCatalogSettingsRepository.snapshot() + ContinueWatchingEnrichmentCache.getSnapshots() (SharedPreferences + JSON decode on main)
```

---

## P0 — Cold start / main-thread blocking

### P0-1. Synchronous JSON + SharedPreferences loads executed from composition (`remember { Repo.ensureLoaded() }`)

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:251-261`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:308-317`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:332-357`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:405-408`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:715-718`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/sync/ProfileSettingsSync.kt:78-85`, `:359-373`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/watched/WatchedRepository.kt:168-181`, `:234-263`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/watchprogress/WatchProgressRepository.kt:308-322`, `:363-406`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/player/PlayerSettingsRepository.kt:252` + `:362`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/library/LibraryRepository.kt:119-123`, `:165`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/addons/AddonRepository.kt:72-103`

**What is wrong**

`MainAppContent` (the root composable for the whole app) invokes repository disk loaders *inside `remember { ... }` blocks during composition*, on the Main dispatcher. These loaders read SharedPreferences and run `kotlinx.serialization` JSON decodes synchronously:

```kotlin
// MainAppContent.kt:251-261
if (ownsAppRuntime) {
    remember { EpisodeReleaseNotificationsRepository.ensureLoaded() }
    remember { CollectionSyncService.startObserving() }
    remember { ProfileSettingsSync.startObserving() }   // -> ensureRepositoriesLoaded()
}
...
// MainAppContent.kt:309-312
val librarySourceMode by remember {
    LibraryRepository.ensureLoaded()
    LibraryRepository.uiState
}.collectMappedAsState { it.sourceMode }
...
// MainAppContent.kt:349-352
val watchedUiState by remember {
    WatchedRepository.ensureLoaded()
    WatchedRepository.uiState
}.collectAsStateWithLifecycle()
// MainAppContent.kt:354-357
val completedDownloads by remember {
    DownloadsRepository.ensureLoaded()
    DownloadsRepository.uiState
}.collectMappedAsState { it.completedItems }
```

`WatchedRepository.ensureLoaded()` -> `loadFromDisk()` -> `readStoredPayload()`:
```kotlin
// WatchedRepository.kt:234-241
val payload = WatchedStorage.loadPayload(profileId).orEmpty().trim()
...
json.decodeFromString<StoredWatchedPayload>(payload)
```
`WatchProgressRepository.ensureLoaded()` -> `loadFromDisk()` -> `WatchProgressCodec::decodePayload` (large payload; up to whole watch history). `ProfileSettingsSync.startObserving()` -> `ensureRepositoriesLoaded()` loads 15 repositories in sequence (Theme, PosterCardStyle, CustomPosterUrl, CardDepth, Player, StreamBadge, Debrid, Tmdb, MdbList, MetaScreen, CollectionMobile, ContinueWatchingPreferences, Tracking, TraktComments, EpisodeReleaseNotifications) inside composition:
```kotlin
// ProfileSettingsSync.kt:78-85
fun startObserving() {
    if (observeJob?.isActive == true) return
    ensureRepositoriesLoaded()
    ProviderCredentialSync.startObserving()
    MediaServerSync.startObserving()
    observeLocalChangesAndPush()
}
```
`AddonRepository.initialize()` (`MainAppContent.kt:308`) also reads prefs + parses installed addon URLs and fires one network refresh per enabled addon.

**Why it costs**

- This runs on the **main thread before the first frame of `MainAppContent` is drawn**, directly adding to cold-start time and `Displayed` latency. `StoredWatchedPayload` / `StoredWatchProgressPayload` can hold thousands of items; JSON decoding dominates frame budget (tens to hundreds of ms per large payload on mid-range devices).
- Any write that changes one of these flows (e.g., watch progress update) triggers recomposition of the whole `MainAppContent`, but the `remember {}` blocks themselves are one-time; the cost is concentrated at cold start and profile switch (see P0-2).
- Doing side effects inside composition is also unsafe under speculative/preview composition and breaks if the composable leaves/re-enters composition.

**Minimal fix**

1. Remove `ensureLoaded()` calls from `remember {}` in `MainAppContent` (and `HomeScreen:156-159,178-181,362-368`). Treat repositories as a process-level initializer triggered from a coroutine, not from composition.
2. Make each `ensureLoaded()` non-blocking for callers by moving disk reads/decodes to `Dispatchers.Default`/`IO`:
   ```kotlin
   // e.g. WatchedRepository
   fun ensureLoaded() {
       if (hasLoaded || loadJob?.isActive == true) return
       loadJob = scope.launch(Dispatchers.Default) {
           val payload = readStoredPayload(profileId)
           withContext(Dispatchers.Main.immediate) { applyLoaded(payload) }
       }
   }
   ```
   Keep `loadFromDisk` synchronous only for tests/background callers, and have UI collect `uiState` (which starts empty/loading until decoded).
3. Run the one-time "warm load" in `NuvioApplication.onCreate` / an app-scope coroutine launched on `Dispatchers.Default` right after `Application.onCreate`, so it overlaps activity inflation instead of serializing with composition.
4. If synchronous access is unavoidable in the short term, at least move `ensureLoaded` into `LaunchedEffect(Unit)` with `withContext(Dispatchers.Default)` and preload from the previous profile switch (`ProfileRepository.preload` already exists at `ProfileRepository.kt:169-175` and loads watched/progress on Default — but `selectProfile` currently still applies them on Main; see P0-2).

---

### P0-2. Profile selection / gate does ~35 synchronous `onProfileChanged()` disk reloads on the main thread

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/AppGate.kt:113-124` (LaunchedEffect(Unit) on Main)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/AppGate.kt:349-395` (`LaunchedEffect(authState, networkStatusUiState.condition, profileState.profiles)`)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/AppGate.kt:176-186`, `:324-347`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/profiles/ProfileRepository.kt:96-101`, `:104-121`, `:176-217`, `:483-497`

**What is wrong**

`AppGate`'s `LaunchedEffect`s run on the composition dispatcher (Main). `loadCachedProfiles()` decodes the profile payload and then calls `ThemeSettingsRepository.onProfileChanged()` -> `loadFromDisk()` (SharedPreferences + JSON + `AppCompatDelegate.setApplicationLocales`):
```kotlin
// AppGate.kt:118-124
LaunchedEffect(Unit) {
    if (!ownsAppRuntime) return@LaunchedEffect
    NetworkStatusRepository.ensureStarted()
    MemberAccessRepository.ensureStarted()
    ProfileRepository.loadCachedProfiles()
    AvatarRepository.fetchAvatars()
}
```
```kotlin
// ProfileRepository.kt:96-101
fun loadCachedProfiles(): Boolean {
    val stored = decodeStoredPayload() ?: return false
    loadedCacheForUserId = stored.userId
    applyStoredPayload(stored)
    ThemeSettingsRepository.onProfileChanged()
    return _state.value.profiles.isNotEmpty()
}
```
When the gate resolves (or auto-skips a single profile, or remembered startup selects the profile), `ProfileRepository.selectProfile()` is called on Main and synchronously runs `onProfileChanged()` for ~35 repositories:
```kotlin
// ProfileRepository.kt:176-217 (abridged)
fun selectProfile(profileIndex: Int) {
    activeProfileIndex = profileIndex
    CustomPosterUrlRepository.onProfileChanged()
    ...
    persist()                                  // JSON-encodes full profile payload on main
    WatchedRepository.onProfileChanged(profileIndex)   // prefs + JSON decode if preload not ready
    TrackingSettingsRepository.onProfileChanged()
    TrackingProviderRegistry.onProfileChanged()
    LibraryRepository.onProfileChanged(profileIndex)   // prefs + JSON decode
    ...
    WatchProgressRepository.onProfileChanged(profileIndex)
    AddonRepository.onProfileChanged(profileIndex)
    ...
    ThemeSettingsRepository.onProfileChanged() // -> loadFromDisk -> setApplicationLocales
    ...
    HomeRepository.clear()
    ...
    ProfileSettingsSync.onProfileChanged()
}
```
`WatchedRepository.onProfileChanged` -> `loadFromDisk` runs on Main (even when `payloadPreload` is present it still builds `associateBy` maps and publishes large state on Main); `WatchProgressRepository.onProfileChanged` -> `loadFromDisk` -> `replaceLocalEntries` and `publish()` on Main; `AvatarRepository.fetchAvatars()` synchronously hydrates a cached avatar catalog from SharedPreferences/JSON on Main (`AvatarRepository.kt:112-126`).

**Why it costs**

This is the transition the user stares at right after splash. It blocks the main thread with multiple SharedPreferences reads + JSON decodes (profiles, watched, progress, library, addons, settings) plus `persist()` JSON encode, and can also re-trigger locale application (`ThemeSettingsRepository.loadFromDisk:90`). On devices with large libraries it routinely exceeds 16ms/frame budget and can visibly freeze the gate animation or delay first Home frame.

**Minimal fix**

- Make `ProfileRepository.selectProfile` a suspend function or run it in a `Dispatchers.Default` coroutine, and have every `onProfileChanged` dispatch its load to its own `scope` on `Dispatchers.Default`, publishing the new state on Main. The state holders already own `scope` (`ProfileRepository.kt:74`, `WatchedRepository`, `WatchProgressRepository`, etc.).
- For the fast path, keep using `preload` (`ProfileRepository.kt:169-175`) but await it before switching and publish prepared projections, instead of decoding/rebuilding on Main in `onProfileChanged`.
- In `AppGate`, run `ProfileRepository.loadCachedProfiles()` inside `withContext(Dispatchers.Default)` (or make the repository method dispatch internally). Same for `AvatarRepository.hydrateFromCacheIfNeeded()`.

---

### P0-3. `MainActivity.onCreate` performs large synchronous initialization before/around `super.onCreate` and `setContent`

**Files/lines**
- `composeApp/src/androidMain/kotlin/com/nuvio/app/MainActivity.kt:84-172`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/settings/ThemeSettingsStorage.android.kt:36-39`, `:115-123`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/settings/AppIconPlatform.android.kt:29-34`, `:68-89`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/downloads/AndroidDownloadStore.kt:22-26`, `:71-82`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/downloads/DownloadsPlatformDownloader.android.kt:22-30`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/core/diagnostics/SentryInitializer.kt:28-40`, `:42-87`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/notifications/EpisodeReleaseNotificationPlatform.android.kt:71-74`, `:283-300`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/downloads/DownloadsLiveStatusPlatform.android.kt:28-31`, `:254-271`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/addons/AddonPlatform.android.kt:93-101`

**What is wrong**

`onCreate` does a large amount of synchronous work on the main thread before `setContent`:

1. **63 `*.initialize(applicationContext)` calls** (`MainActivity.kt:92-158`), most of which call `context.getSharedPreferences(name, MODE_PRIVATE)` on a *different* preference file (e.g., `AuthStorage.android.kt:12-15`, `ProfileStorage.android.kt:10-13`, `WatchedStorage`, `WatchProgressStorage`, `LibraryStorage`, `PlayerSettingsStorage.android.kt:230`, `DownloadsStorage`, etc.). Each distinct file is a separate XML parse/load coordinated by `SharedPreferencesImpl`. 60+ distinct pref files are touched on every launch, even though most are not needed until later screens.
2. **Before `super.onCreate`**: `ThemeSettingsStorage.initialize` reads the stored language and calls `AppCompatDelegate.setApplicationLocales(...)` (`ThemeSettingsStorage.android.kt:36-39`); `AppIconPlatform.initialize` calls `PackageManager.getComponentEnabledSetting` up to 7 times (7 binder IPCs) and possibly `setComponentEnabledSetting` (`AppIconPlatform.android.kt:68-89`).
3. **`SentryInitializer.start(application)`** runs before `super.onCreate`: reads `SentrySettingsStorage` preference, then `SentryAndroid.init` on main thread (`SentryInitializer.kt:28-87`).
4. **`AudioSyncFallback.initialize`** -> `AsrModel.initialize` -> `publish()` -> `isReady()` -> `AsrModelFiles.isComplete` does up to 8 `File.isFile`/`length()` disk stats on main thread (`AudioSyncFallback.kt:590-603`, `AsrModel.kt:39-59`, `AsrModelFilesAndroid.kt:12-14`).
5. **`DownloadsPlatformDownloader.initialize`** constructs `AndroidDownloadScheduler`, whose `AndroidDownloadStore` immediately calls `load()` in its constructor:
   ```kotlin
   // AndroidDownloadStore.kt:22-26
   internal class AndroidDownloadStore(private val directory: File) {
       private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }
       private val lock = Any()
       private val state = MutableStateFlow(load())
   ```
   ```kotlin
   // AndroidDownloadStore.kt:71-82
   private fun load(): Map<String, AndroidDownloadTransfer> = directory.listFiles().orEmpty()
       .filter { it.name.endsWith(".json") || it.name.endsWith(".json.bak") }
       ...
       .mapNotNull { file -> runCatching {
           json.decodeFromString<AndroidDownloadTransfer>(AtomicFile(file).readFully().decodeToString())
       }.getOrNull() }
   ```
   This is main-thread `listFiles()` + file reads + JSON decode for every download transfer on every cold start.
6. **Two notification channels** are created in `DownloadsLiveStatusPlatform.initialize` and `EpisodeReleaseNotificationPlatform.initialize`, each calling `runBlocking { getString(...) }` on the main thread (`EpisodeReleaseNotificationPlatform.android.kt:294,297`, `DownloadsLiveStatusPlatform.android.kt:265,268`).
7. `AddonHttpClientProvider.initialize` builds an `OkHttpClient` with `Cache(File(cacheDir, "addon_http"), ...)` on main (`AddonPlatform.android.kt:93-101`).

**Why it costs**

These are all serialized before the first Compose frame: binder IPC (~0.1–1 ms each × 7), SharedPreferences file discovery/load, disk stats, AtomicFile reads, `SentryAndroid.init`, and Compose resource `runBlocking` calls. Even if individual calls are a few ms, the aggregate is a measurable cold-start regression (often 50–200 ms on low/mid-end devices), and `AndroidDownloadStore.load()` scales with the number of downloads. Doing `AppCompatDelegate.setApplicationLocales` before `super.onCreate` can also trigger an extra AppCompat locale/config pass on the first activity, and `hasEnabledComponent` calls `getComponentEnabledSetting` twice for the default icon in the no-enabled case.

**Minimal fix**

- Replace per-storage `initialize(context)` entry points with a single `AppStorage.init(context)` called once in `NuvioApplication.onCreate`, storing `applicationContext`; make individual storages obtain `SharedPreferences` lazily on first access (`by lazy` / `context.getSharedPreferences`). This removes ~60 eager pref-file opens from `MainActivity.onCreate` and removes initialization order hazards.
- Move `AppIconPlatform.initialize`, `SentryInitializer.start`, `AudioSyncFallback`/`AsrModel` readiness stats, and `AndroidDownloadStore.load()` off the main thread (app-scope `Dispatchers.IO` coroutine or `WorkManager`/lazy init on first downloads screen access). `AndroidDownloadStore` should load lazily on first `get()`/`begin()` from an IO dispatcher.
- Do not call `ThemeSettingsStorage.applySelectedAppLanguage` inside `initialize` before `super.onCreate`; read the stored language and call `AppCompatDelegate.setApplicationLocales` only if it differs from the current `LocaleListCompat`, on the main thread after `super.onCreate` (or in `NuvioApplication`), and avoid applying it a second time in `ThemeSettingsRepository.loadFromDisk` (see P1-2).
- Cache the resolved channel names (or use non-Compose resource lookup / `runBlocking` only when actually creating the channel, off main).

---

## P1 — Recomposition, main-thread work on hot paths, memory

### P1-1. `HomeScreen` is a monolithic composable reading 15+ `StateFlow`s and recomputing heavy projections in composition on Main

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:139-183` (flow reads)
- `HomeScreen.kt:213-583` (large `remember` projections dependent on watched/progress/preferences)
- `HomeScreen.kt:921-985` (section maps, badge resolution, `ScreenActivityEffect` calling `resolveWatchedBadgesBulk`)
- `HomeScreen.kt:551-586` (`buildHomeContinueWatchingItems`, shuffle, split)

**What is wrong**

`HomeScreen` collects ~15 flows at the top level (`HomeRepository.uiState`, `HomeCatalogSettingsRepository.uiState`, `CollectionRepository.collections`, `ContinueWatchingPreferencesRepository.uiState`, `WatchedRepository.uiState`, `WatchedRepository.fullyWatchedSeriesKeys`, `WatchProgressRepository.uiState`, `CloudLibraryRepository.uiState`, `NetworkStatusRepository.uiState`, `TrackingSettingsRepository.uiState`, `ProfileRepository.state`, `ContinueWatchingEnrichmentCache.generation`, `CalendarRepository.premieres`, `ServerRepository.uiState`, `CustomPosterUrlRepository` pattern...). Any emission invalidates the entire `HomeScreen` scope, and although individual derivations are inside `remember(key)`, the heavy ones still run **synchronously during composition on Main**:

```kotlin
// HomeScreen.kt:248-267
val allNextUpSeedCandidates = remember(
    watchProgressUiState.entries,
    watchProgressUiState.hiddenContentIds,
    nextUpWatchedItems,
    progressProviderOwnsCompletedHistory,
    continueWatchingPreferences.upNextFromFurthestEpisode,
) {
    buildHomeNextUpSeedCandidates(...)
}
```
```kotlin
// HomeScreen.kt:551-571
val allContinueWatchingItems = remember(...) {
    buildHomeContinueWatchingItems(...)
}
```
`buildHomeNextUpSeedCandidates` iterates all progress entries and all watched items (`HomeScreen.kt:1349-1390`), groups by series, filters; `buildHomeContinueWatchingItems` sorts and maps up to `HomeContinueWatchingMaxRecentProgressItems = 300` (`HomeScreen.kt:1312`) entries plus cached items; `resolveWatchedBadgesBulk` (`HomeScreen.kt:945-958`) crosses items × progress and runs in `ScreenActivityEffect` on Main; `mergeHomeNextUpItemsWithCache`, `filterNextUpItemsByCurrentSeeds`, `latestCompletedBySeries`, `completedSeriesCandidates`, etc. all allocate maps/sets on Main.

Also `HomeScreen`'s `LaunchedEffect(Unit)` block performs synchronous loads (P0-1):
```kotlin
// HomeScreen.kt:139-149
LaunchedEffect(Unit) {
    AddonRepository.initialize()
    CollectionRepository.initialize()
    ContinueWatchingPreferencesRepository.ensureLoaded()
    WatchedRepository.ensureLoaded()
    WatchProgressRepository.ensureLoaded()
    ...
}
```

**Why it costs**

- One watch-progress/watched emission (frequent: progress saved on playback, pull-sync) invalidates the full `HomeScreen` scope. Compose re-evaluates all `remember` keys and cheap recompositions, and the heavy list derivations run on the Main thread inside composition. For large watch histories this easily exceeds a frame and causes scroll jank / dropped frames on Home.
- Reading all flows at the top level means unrelated changes (e.g., `NetworkStatusRepository` condition, `ProfileRepository.state`) also recompose the entire screen body and force re-evaluation of downstream state reads, even if individual child composables skip.

**Minimal fix**

- Split `HomeScreen` into smaller state holders/sections: hoist each flow read into the smallest composable that consumes it (e.g., continue-watching list reads progress flows; catalog rows read `homeUiState.sections`). Prefer `collectMappedAsState { }` with narrowed selectors as already done in `MainAppContent` for `networkCondition`/`serverRevision`.
- Move expensive projections (`buildHomeNextUpSeedCandidates`, `buildHomeContinueWatchingItems`, `resolveWatchedBadgesBulk`, `mergeHomeNextUpItemsWithCache`, sorting) off the Main thread: run on `Dispatchers.Default` in a `produceState`/repository flow producer, and publish an immutable `HomeProjection` data class to a single `StateFlow`. The existing `withContext(Dispatchers.Default)` block at `HomeScreen.kt:701` already does resolution off-main — extend the same pattern to the synchronous derivations done in `remember`.
- Avoid `remember` blocks with heavy computation that depend on whole `List` instances; use `derivedStateOf` only for cheap derived values, and keep expensive work in coroutines (`snapshotFlow` + `map`/`flowOn(Dispatchers.Default)`).

---

### P1-2. Locale/theme loading and `setApplicationLocales` executed multiple times per launch, in composition and before `super.onCreate`

**Files/lines**
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/settings/ThemeSettingsStorage.android.kt:36-39`, `:100-123`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/App.kt:96-104` (`AppEnvironment`)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/settings/ThemeSettingsRepository.kt:50-60`, `:75-93`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/MainActivity.kt:92`

**What is wrong**

`ThemeSettingsStorage.initialize` (called from `MainActivity.onCreate:92`, before `super.onCreate`) already reads the language preference and calls `AppCompatDelegate.setApplicationLocales`:
```kotlin
// ThemeSettingsStorage.android.kt:36-39
fun initialize(context: Context) {
    preferences = context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE)
    applySelectedAppLanguage(loadSelectedAppLanguage() ?: AppLanguage.DEVICE.code)
}
```
Then the first composition of `AppEnvironment` calls `ThemeSettingsRepository.ensureLoaded()`, which calls `loadFromDisk()`:
```kotlin
// App.kt:96-99
val selectedTheme by remember {
    ThemeSettingsRepository.ensureLoaded()
    ThemeSettingsRepository.selectedTheme
}.collectAsStateWithLifecycle()
```
```kotlin
// ThemeSettingsRepository.kt:75-92
fun applyProfileTheme(profileId: Int) { ... }}
private fun loadFromDisk() {
    hasLoaded = true
    applyProfileTheme(ProfileRepository.activeProfileId)
    ...
    val appLanguage = AppLanguage.fromCode(ThemeSettingsStorage.loadSelectedAppLanguage())
    ThemeSettingsStorage.applySelectedAppLanguage(appLanguage.code)
    ...
}
```
And again on every profile change via `ProfileRepository.selectProfile()` -> `ThemeSettingsRepository.onProfileChanged()` -> `loadFromDisk()` -> `applySelectedAppLanguage(...)`.

**Why it costs**

- The locale preference is read and applied 2–3 times during startup, including once before `super.onCreate` (unsupported/risky ordering for `AppCompatActivity`) and once from composition (P0-1 class).
- `AppCompatDelegate.setApplicationLocales` performs persisted-service / AppCompat delegate work and, when the locale actually differs (e.g., after a profile switch where profiles have different languages, or first install with non-device language), can trigger a configuration change / activity recreation — a full-screen relayout on the startup path.
- `ThemeSettingsStorage.loadSelectedAppLanguage` also performs a legacy-key read and a write on startup if the legacy key exists (`ThemeSettingsStorage.android.kt:100-108`), adding prefs commit pressure.

**Minimal fix**

- Delete the `applySelectedAppLanguage` call from `ThemeSettingsStorage.initialize` (or make `initialize` only bind prefs). Apply the locale once after `super.onCreate` in `MainActivity` (or in `NuvioApplication`), guarded by comparison with the current locale:
  ```kotlin
  val desired = ... // cached
  if (AppCompatDelegate.getApplicationLocales() != desired) AppCompatDelegate.setApplicationLocales(desired)
  ```
- In `ThemeSettingsRepository.loadFromDisk`, only call `applySelectedAppLanguage` when the value changed since last applied (store `lastAppliedLanguage` in memory).
- Remove the composition-time `ensureLoaded()` in `AppEnvironment`; load themes in the app-scope initializer (parallel with other storage loads on Default), and let `selectedTheme`/`amoledEnabled` flows emit defaults until loaded.

---

### P1-3. `HomeCatalogSettingsRepository.snapshot()` and `ContinueWatchingEnrichmentCache.getSnapshots()` decode SharedPreferences JSON inside composition, twice per launch

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:156-159`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:178-181`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:362-379`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeCatalogSettingsRepository.kt:191-207`, `:334-363`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/watchprogress/ContinueWatchingEnrichmentCache.kt:170-198`

**What is wrong**

```kotlin
// HomeScreen.kt:156-159
val homeSettingsUiState by remember {
    HomeCatalogSettingsRepository.snapshot()
    HomeCatalogSettingsRepository.uiState
}.collectAsStateWithLifecycle()
```
`snapshot()` calls `ensureLoaded()`, which reads SharedPreferences and runs `json.decodeFromString<StoredHomeCatalogSettingsPayload>(payload)` on the Main thread during the first composition (`HomeCatalogSettingsRepository.kt:334-363`).

```kotlin
// HomeScreen.kt:362-369
var cachedSnapshots by remember(activeProfileId, effectiveWatchProgressSource, cwCacheGeneration) {
    mutableStateOf(
        ContinueWatchingEnrichmentCache.getSnapshots(
            profileId = activeProfileId,
            source = effectiveWatchProgressSource,
        ),
    )
}
```
`getSnapshots` -> `loadPayload` -> `ContinueWatchingEnrichmentStorage.loadPayload(...)` + `json.decodeFromString<CachedEnrichmentPayload>(raw)` (`ContinueWatchingEnrichmentCache.kt:170-190`) synchronously in the `remember` calculation. Then `ScreenActivityEffect` at lines 372-379 does the same read *again* on Main right after entering composition (cache hit in map, but still the first call was on main). `TrackingSettingsRepository.ensureLoaded()` at line 179 does another prefs + JSON decode in composition.

**Why it costs**

These payloads include home catalog item preferences and cached next-up/in-progress enrichment snapshots (potentially large lists with poster/backdrop URLs). Decoding them on main inside composition adds to the first frame of Home and runs after already blocking loads in `MainAppContent`.

**Minimal fix**

- Make `HomeCatalogSettingsRepository.ensureLoaded()` asynchronous (launch decode on `Dispatchers.Default`, publish into `_uiState`), and remove `snapshot()` from composition (the `uiState` already reflects loaded settings once published). If a synchronous snapshot is needed for initial render, load it once in `NuvioApplication`/app scope before `setContent`.
- In `HomeScreen`, replace the `remember { ContinueWatchingEnrichmentCache.getSnapshots(...) }` initial value with a cheap empty state and load snapshots in `LaunchedEffect` under `withContext(Dispatchers.Default)`, then update state on Main. Delete the duplicate `ScreenActivityEffect` re-read or make it a cached suspend call.

---

### P1-4. Per-card subscriptions with non-lifecycle `collectAsState` (`rememberPosterCardStyleUiState` / `rememberCardDepthStyleUiState`)

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/CardDepthEffect.kt:5`, `:17-31`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/PosterCardStyleCompose.kt:5-11`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/ShelfComponents.kt:138`, `:158`, `:170-196`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomePosterCard.kt:24`
- Other call sites: `HomeCollectionRowSection.kt:100`, `HomeCatalogSection.kt:70`, `HomeContinueWatchingSection.kt:682,903,1041`, `CalendarEpisodeCard.kt:42`, `CatalogScreen.kt:88`, `DetailPosterRailSection.kt:51`, `DetailSeriesContent.kt:1010,1202`, `DownloadArtwork.kt:59`, etc.

**What is wrong**

```kotlin
// CardDepthEffect.kt:17-31
@Composable
fun rememberCardDepthStyleUiState(): CardDepthStyleUiState {
    CardDepthStyleRepository.ensureLoaded()
    val uiState by CardDepthStyleRepository.uiState.collectAsState()
    return uiState
}

@Composable
fun Modifier.nuvioCardDepth(shape: Shape, surface: NuvioCardDepthSurface, fallbackBorderAlpha: Float = 0f): Modifier {
    val state = rememberCardDepthStyleUiState()
    ...
}
```
```kotlin
// PosterCardStyleCompose.kt:8-11
@Composable
internal fun rememberPosterCardStyleUiState(): PosterCardStyleUiState {
    PosterCardStyleRepository.ensureLoaded()
    val uiState by PosterCardStyleRepository.uiState.collectAsState()
    return uiState
}
```
Every `NuvioPosterCard` calls `rememberPosterCardStyleUiState()` (`ShelfComponents.kt:138`) and then `Modifier.nuvioCardDepth(...)` (`ShelfComponents.kt:158`) which calls `rememberCardDepthStyleUiState()` again. That is **2 `collectAsState()` collectors per card**, using `collectAsState` (not `collectAsStateWithLifecycle`) so each keeps collecting while the composable remains in composition even when the Activity is stopped or the tab is `CREATED` (see P1-6). It also calls `ensureLoaded()` on every card's composition (cheap after first load, but still a function call/branch per card and a composition-phase side effect).

With Home's visible shelves (e.g., 3–6 rows × 4–6 visible cards = 15–36 cards) this creates 30–72 collectors, and any poster style / card depth settings change invalidates all of them (expected, but each card recomposes separately rather than observing a hoisted state). More importantly, when a user scrolls, each newly composed card allocates its own `collectAsState` coroutine/state wrapper instead of sharing one.

**Why it costs**

- Collection continues off-lifecycle (`collectAsState`) in background/inactive tabs and screens.
- N cards → 2N collectors and 2N `State` objects retained for all composed cards (memory + allocation churn during scrolling).
- On settings change, invalidation fans out across every card directly rather than through one hoisted value.

**Minimal fix**

- Hoist these two repositories once at a screen/app level:
  ```kotlin
  val posterCardStyle by PosterCardStyleRepository.uiState.collectAsStateWithLifecycle()
  val cardDepthState by CardDepthStyleRepository.uiState.collectAsStateWithLifecycle()
  CompositionLocalProvider(
      LocalPosterCardStyle provides posterCardStyle,
      LocalCardDepthStyle provides cardDepthState,
  ) { ... }
  ```
  and have `rememberPosterCardStyleUiState()`/`rememberCardDepthStyleUiState()` return the local value (or use `staticCompositionLocalOf` at the root `NuvioTheme`/`MainAppContent`). This keeps one subscription per app/screen and makes state reads cheap.
- Replace all remaining `collectAsState` calls with `collectAsStateWithLifecycle` (there are 29 occurrences in `composeApp/src/commonMain` + `androidMain`; see grep results, notably `Components.kt:473` toast host, `DownloadRows.kt:71-72`, `PlayerTimeline.kt:209`, `FolderDetailScreen.kt:86-90`, etc.).

---

### P1-5. `NuvioShelfSection` recomputes duplicate-safe keys on every composition; per-item lambdas break skipping

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/ShelfComponents.kt:93-108`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/DuplicateSafeLazyKeys.kt:11-25`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomeCatalogSection.kt:80-92`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomeCollectionRowSection.kt:100-107`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomePosterCard.kt:24-49`

**What is wrong**

```kotlin
// ShelfComponents.kt:93-108
LazyRow(...) {
    if (key != null) {
        items(
            items = entries.withDuplicateSafeLazyKeys(key),
            key = { entry -> entry.lazyKey },
        ) { keyedEntry -> ... }
    }
}
```
`entries.withDuplicateSafeLazyKeys(key)` builds a `groupingBy(...).eachCount()` map, an occurrences map, and a new `List<DuplicateSafeLazyEntry<T>>` **every time the `LazyRow` content lambda recomposes**. The `LazyRow` content lambda is re-executed on any recomposition of the row scope (e.g., every time `HomeScreen` recomposes from a flow emission, scroll state change, or watched keys change). Each shelf row on Home re-runs this for its entries (up to `HOME_CATALOG_PREVIEW_LIMIT = 18` entries/section) and allocates fresh wrapper objects.

Additionally, `HomeCatalogSection.kt:90-91` allocates new capturing lambdas per item on every recomposition:
```kotlin
) { item ->
    HomePosterCard(
        ...
        onClick = onPosterClick?.let { { it(item) } },
        onLongClick = onPosterLongClick?.let { { it(item) } },
    )
}
```
Because the lambdas capture the loop `item`, their equality changes per recomposition/item, so `HomePosterCard`/`NuvioPosterCard` cannot be skipped and re-run their bodies (including `rememberPosterCardStyleUiState`, `formatReleaseDateForDisplay`, Coil `ImageRequest` `remember` checks, `AsyncImage` parameter comparisons) on every parent recomposition.

`HomePosterCard.kt:43,48` also computes date formatting and membership lookup during every composition:
```kotlin
detailLine = if (isLandscapeMode || posterCardStyle.hideLabelsEnabled) null else item.releaseInfo?.let { formatReleaseDateForDisplay(it) },
...
isInLibrary = isInLibrary ?: LocalLibraryMembershipLookup.current.contains(item.id, item.type),
```

**Why it costs**

- Per-section allocation of key maps/wrapper lists on every Home recomposition; multiplied across every shelf row and every flow emission.
- Unstable click lambdas re-run every visible card's composable body on parent recomposition (dozens of cards × `AsyncImage`/state reads), defeating Compose skipping.
- Repeated date formatting / membership lookups in composition.

**Minimal fix**

- Hoist keying out of the lazy scope:
  ```kotlin
  val keyedEntries = remember(entries, key) { entries.withDuplicateSafeLazyKeys(key) }
  // pass keyedEntries to LazyRow (make key a stable parameter)
  ```
  or compute keyed rows in the producer (`HomeScreen`) where the data is already immutable.
- Make item click lambdas stable: hoist `onClick = { preview -> onPosterClick?.invoke(preview) }` (captures only the stable callback) or use `remember(onPosterClick) { { item: MetaPreview -> ... } }`; change `HomePosterCard` to accept the callback and item separately or wrap in `key(item.stableKey())` so lambda identity is stable per key. Prefer passing `onClick = onPosterClick` and invoking with `item` inside the child, or annotate with `@Composable` memoization.
- Cache `formatReleaseDateForDisplay(item.releaseInfo)` in a `remember(item.releaseInfo)` (or precompute in the model) and hoist the membership lookup with a screen-level lookup map rather than per-card closure.

---

### P1-6. `RootTabHost` keeps every visited tab composed forever (memory + hidden recomposition/measure)

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/RootTabHost.kt:40-69`, `:72-106`

**What is wrong**

```kotlin
// RootTabHost.kt:42-48
key(profileId) {
    val tabStateHolder = rememberSaveableStateHolder()
    val visitedTabs = remember { mutableSetOf<AppScreenTab>() }
    val displayedTabs = remember(selectedTab) { (visitedTabs + selectedTab).toList() }
    SideEffect { visitedTabs += selectedTab }

    Layout(modifier = modifier.fillMaxSize(), content = {
        displayedTabs.forEach { tab ->
            key(tab) { RootTabPane(tab = tab, active = hostActive && tab == selectedTab, ...) }
        }
    }) { measurables, constraints ->
        val placeable = measurables[displayedTabs.indexOf(selectedTab)].measure(constraints)
        layout(placeable.width, placeable.height) { placeable.placeRelative(0, 0) }
    }
}
```
`RootTabPane` always calls `content(tab)` regardless of `active`, only swapping `LocalLifecycleOwner` (`maxLifecycle = CREATED`) and `LocalScreenActive`. Once a tab has been visited, it is never removed from `displayedTabs`/composition until `profileId` changes (`key(profileId)` resets the whole host, dropping all state).

**Why it costs**

- After visiting Home, Search, Library and Profile, all four screens remain composed in the tree for the rest of the session. All their `remember`ed state, list state, cached lists, LaunchedEffect scopes, and draw/layout nodes stay alive — significant retained RAM (Library/Search can hold large lists and images) and `RootTabHost`'s parent recompositions still traverse the inactive panes' composition (they skip drawing, but `Layout` still measures only the active placeable — inactive composables remain in composition and their non-lifecycle effects/collects keep running; note `collectAsState` sites like P1-4 are not lifecycle-aware).
- Any `LaunchedEffect` in an inactive tab that does **not** gate on `LocalScreenActive` keeps running while detached (e.g., `HomeScreen.kt:513-521` premiere timer, see P1-7). `collectAsState` collectors in inactive tabs also keep collecting.

**Minimal fix**

- Keep only the active tab composed, and use `SaveableStateProvider` (already available via `tabStateHolder`) to preserve scroll/state without keeping composition:
  ```kotlin
  tabStateHolder.SaveableStateProvider(selectedTab.name) {
      CompositionLocalProvider(LocalLifecycleOwner provides lifecycleOwner, LocalScreenActive provides true) {
          content(selectedTab)
      }
  }
  ```
  Removing `displayedTabs`/`visitedTabs` retains state via `SaveableStateHolder` without retaining composition-heavy subtrees (and re-enters Home/ Search lazily). If instant tab-switch is required, keep at most the previous tab (1 retained) instead of unbounded `visitedTabs`.
- Ensure all tab `LaunchedEffect`s are gated by `LocalScreenActive` (`ScreenActivityEffect`) and that flow collectors use `collectAsStateWithLifecycle` (which the lifecycle override already helps with).

---

### P1-7. Always-running Home timers/effects not gated by screen visibility

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:513-521` (premiere clock `while (true)`)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:338-348` (`snapshotFlow` scroll collectors)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:600-631` (scroll-to-top `snapshotFlow` collectors)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomeHeroSection.kt:139-146` (hero auto-scroll every 8s)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:191-211`, `:543-549`

**What is wrong**

```kotlin
// HomeScreen.kt:513-521
var libraryPremiereClockMs by remember { mutableLongStateOf(WatchProgressClock.nowEpochMs()) }
LaunchedEffect(libraryPremiereSeries) {
    while (true) {
        val nowMs = WatchProgressClock.nowEpochMs()
        libraryPremiereClockMs = nowMs
        val nextMs = nextLibraryPremiereChangeMs(libraryPremiereSeries, nowMs) ?: break
        delay((nextMs - nowMs + PREMIERE_RECHECK_MARGIN_MS).coerceAtMost(PREMIERE_RECHECK_MAX_WAIT_MS))
    }
}
```
This is a plain `LaunchedEffect` (not `ScreenActivityEffect(active)`), so with P1-6's retaining of inactive tab composition it keeps rescheduling and updating `libraryPremiereClockMs` while the Home tab is hidden/backgrounded (whenever `libraryPremiereSeries` is non-empty). Each assignment to the `mutableLongStateOf` triggers recomposition of the `HomeScreen` subtree and re-evaluation of `libraryPremiereItems` (`HomeScreen.kt:522-537`), which maps every premiere series.

Similarly, `ScreenActivityEffect(activeProfileId) { ... delay(PREMIERE_REFRESH_DELAY_MS); CalendarRepository.premiereRefreshIds.collect { ... } }` (lines 543-549) is active-gated but uses a dedicated `delay` before collecting, and hero auto-scroll (below) keeps running while Home is active.

Hero auto-scroll:
```kotlin
// HomeHeroSection.kt:139-146
ScreenActivityEffect(autoScrollPage, items.size) { active ->
    if (!active || items.size <= 1) return@ScreenActivityEffect
    delay(HERO_AUTO_SCROLL_INTERVAL_MS)
    while (pagerState.isScrollInProgress) { delay(100L) }
    val nextPage = pagerState.currentPage + 1
    pagerState.animateScrollToPage(nextPage)
}
```
It auto-advances every 8 seconds indefinitely while the Home tab is active, even if the user is reading details or the app is idle. Each page change recomposes `HomeHeroSection` (`visiblePages` is recomputed at lines 177-200 on every recomposition, allocating lists/maps and calling `heroPageOffset`), triggers a new `AsyncImage` for the next page, and runs backdrop focus analysis (P1-8).

**Why it costs**

- Premiere timer wakes the process/composes Home even when user is on another tab or app is backgrounded (if tab retained), and allocates/updates state unnecessarily.
- Hero auto-scroll runs a continuous 8s cycle on the main thread causing pager animation, recomposition, image decodes, and backdrop analysis continuously during any Home idle time — frames + CPU + bandwidth + memory. On a TV/phone left on Home, this is a constant background-like CPU drain.

**Minimal fix**

- Wrap the premiere clock loop in `ScreenActivityEffect(libraryPremiereSeries)` (so it is cancelled when `LocalScreenActive` is false / tab inactive) and stop updating state if the computed `nowMs` doesn't change; use `derivedStateOf`/`produceState` instead of a manually ticking `mutableLongStateOf`.
- Gate hero auto-scroll on actual visibility and user interaction: use `ScreenActivityEffect` (already), plus require `LocalLifecycleOwner` RESUMED and app foreground (e.g., `AppForegroundMonitor`/`LocalScreenActive` covers tab only), and cancel/restart on any touch/scroll (`pagerState.interactionSource`/`isScrollInProgress`). Consider disabling auto-advance after N cycles or when power-save mode is on.
- Compute `visiblePages` inside `remember(currentPage, pageCount, items.size, pagerState)` / derive only what's needed; avoid rebuilding on unrelated recompositions.

---

### P1-8. Hero backdrop focus analysis runs heavy CPU work on up to 3 full images at startup/page change

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomeHeroSection.kt:226-260`, `:300-330`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/BackdropFocus.kt:446-512`
- `BackdropFocus.kt:1-120` (pixel sampling/saliency/dijkstra)

**What is wrong**

For each visible hero page layer (`visiblePages` is up to 3: current, previous, next), the hero calls `rememberBackdropFocusState(layerImageUrl)`, which asynchronously runs `process()` on `Dispatchers.Default`:
```kotlin
// BackdropFocus.kt:492-511
internal suspend fun process() {
    val image = pending ?: return
    val key = url ?: return
    val result = withContext(Dispatchers.Default) {
        runCatching {
            sampleBackdropPixels(image, BackdropFocusSampleWidth)?.let(::analyzeBackdropFocus)
        }.getOrNull()
    }
    ...
}
```
`analyzeBackdropFocus` does pixel sampling, Sobel/edge + saliency, box blur, and a Dijkstra search on a grid (`BackdropFocus.kt` ~300-460). On first launch with hero images, up to three pages kick off this analysis concurrently on `Default` at the same time as other startup work (JSON decodes, network, image decoding), competing for CPU. Every 8s auto-scroll (P1-7) creates a new page layer and triggers another analysis (unless in `BackdropFocusCache`).

Also, while `isResolved` is false, `revealAlpha` is 0 and the hero image is hidden (fading in after analysis), so this CPU work is also on the critical path for the hero becoming visible.

**Why it costs**

- CPU contention on startup and every hero page change; frame drops if it overlaps animation/scroll.
- Hidden hero image until analysis finishes means a blank/placeholder hero for the duration of the analysis + image load.

**Minimal fix**

- Only analyze the current page (not previous/next), and defer analysis until after first frame/idle (e.g., delay or `withFrameNanos`), so startup isn't competing with it.
- Cache and cap: `BackdropFocusCache` may be unbounded? Verify and bound it (LRU/size limit). Use an even smaller sample grid or precompute/cache per URL on disk.
- For preloaded/adjacent pages, skip analysis and reuse a deterministic fallback alignment until the page becomes current.

---

## P2 — Moderate waste

### P2-1. Artificial fixed delays used as readiness fallbacks / UI timers

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:548-554`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:2121-2125`

**What is wrong**

```kotlin
// MainAppContent.kt:548-554
LaunchedEffect(appContentGeneration) {
    if (!ownsAppRuntime) return@LaunchedEffect
    NetworkStatusRepository.ensureStarted()
    EpisodeReleaseNotificationsRepository.refreshAsync()
    kotlinx.coroutines.delay(5_000)
    initialHomeReady = true
}
```
```kotlin
// MainAppContent.kt:2121-2125 (inside `if (profileSwitchLoading)`)
if (profileSwitchLoading) {
    LaunchedEffect(Unit) {
        kotlinx.coroutines.delay(1200)
        profileSwitchLoading = false
    }
}
```
`initialHomeReady` is also set by `HomeScreen` via `onInitialHomeContentRendered` (`MainAppContent.kt:1540`), so the 5s delay is a fallback — but it still fires unconditionally and keeps `initialHomeReady` false for up to 5s if Home's signal is late (e.g., offline / slow addons). It also only sets the state after network + notification refresh started; if `onInitialHomeContentRendered` fires first, the 5s timer still runs to completion doing nothing (cheap, but a lingering coroutine). More importantly, `profileSwitchLoading` is cleared by a hard-coded 1.2s delay rather than by actual content readiness, forcing a minimum 1.2s loading overlay even when profile content is ready quickly, or cutting off early if it's slow.

**Why it costs**

A fixed 1.2s lock on profile switching and a fallback that can hold the launch screen for 5s when content is ready but the signal was missed, directly inflating perceived launch/profile-switch latency.

**Minimal fix**

- Remove the unconditional `delay(5_000)`: make `initialHomeReady` derive from actual content signals (`onInitialHomeContentRendered`, `homeUiState`, or timeout via `withTimeoutOrNull` that cancels once ready). Cancel the fallback once `initialHomeReady` becomes true.
- Replace `delay(1200)` with a signal from the content-loading path (or a short animation cap), and cancel when the actual readiness callback arrives.

---

### P2-2. Launch animation decodes Lottie JSON before the system splash can be dismissed

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/LaunchAnimation.kt:36-63`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/MainActivity.kt:162-171`

**What is wrong**

```kotlin
// LaunchAnimation.kt:44-52
val result = rememberLottieComposition(cache = null) {
    LottieCompositionSpec.JsonString(Res.readBytes(animationPath).decodeToString())
}
val setLoading = LocalLaunchAnimationLoading.current
if (setLoading != null && !result.isComplete) {
    DisposableEffect(setLoading) {
        setLoading(true)
        onDispose { setLoading(false) }
    }
}
```
```kotlin
// MainActivity.kt:162-165
var loadingAnimation = false
val launchIcon = AppIconOption.fromPlatformName(intent?.component?.className?.substringAfterLast('.'))
splashScreen.setKeepOnScreenCondition { loadingAnimation }
```
`LaunchAnimation` reads the splash animation asset and parses a Lottie JSON string (`Res.readBytes(...).decodeToString()` + compottie parse), and while that is incomplete it keeps the Android splash screen on screen (`loadingAnimation = true`). `cache = null` disables composition caching. Then the intro animation is played in full (`progress.animateTo(1f, tween(duration))`) before `onIntroFinished` sets `introPending = false`; `AppGate` holds `launchScreenVisible` while `introPending` (`AppGate.kt:420-424`), even though Home content may already be ready underneath.

**Why it costs**

- Cold start cannot dismiss the system splash until the Lottie asset is read/parsed (plus `Res.readBytes` on Android may hit resources/assets).
- The full intro animation duration is additive to startup, and the background (`HomeScreen`) may already be loading/rendering underneath, wasting frames and CPU that can't be shown.

**Minimal fix**

- Do not tie `splashScreen.setKeepOnScreenCondition` to Lottie parsing; dismiss splash when the first Compose frame/app gate is ready, and let the launch animation overlay fade in if still needed.
- Preload Lottie composition in a background app-scope coroutine and keep a process-level cached `LottieComposition` (`cache = ...`), or replace the startup animation with a static wordmark + short fade.
- Skip/abbreviate the intro animation when Home is already ready or on warm starts, and cap `introPending` with a short max duration.

---

### P2-3. `AndroidDownloadStore` eagerly scans and parses all download files on construction

**Files/lines**
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/downloads/AndroidDownloadStore.kt:22-26`, `:71-82`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/features/downloads/AndroidDownloadScheduler.kt:37-39`
- `composeApp/src/androidMain/kotlin/com/nuvio/app/MainActivity.kt:154`

**What is wrong**

Covered partly in P0-3; isolated here because it is a clear disk+JSON hotspot independent of the pref-file fanout. `DownloadsPlatformDownloader.initialize(applicationContext)` -> `AndroidDownloadScheduler(context)` -> `val store = AndroidDownloadStore(File(context.filesDir, "download-transfers"))`; the store constructor evaluates `MutableStateFlow(load())`, where `load()` lists the directory, reads each `.json`/`.json.bak` with `AtomicFile.readFully()`, and decodes JSON for every transfer — all on Main during `onCreate`.

**Why it costs**

O(number of downloads) file reads + parses on every cold start, even if the user never opens Downloads. With dozens/hundreds of downloads or large transfer records this can be tens of ms and add GC pressure (temporary strings/maps).

**Minimal fix**

Make `AndroidDownloadScheduler` store lazy (`by lazy`) and load in an IO coroutine when the downloads UI/worker first asks; or move the constructor call to a background initializer. Also `DownloadsRepository.loadFromDisk()` (`DownloadsRepository.ensureLoaded()` from composition, see P0-1) should read on `Dispatchers.IO`.

---

### P2-4. `runBlocking { getString(...) }` on main-thread paths in common code

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/profiles/ProfileRepository.kt:79` (used in `verifyPinLocally`, called from profile selection on main)
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeCatalogDefinitions.kt:55`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/servers/ServerCatalog.kt:103`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/details/components/DetailSeriesContent.kt:1529-1538`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/settings/DebridSettingsPage.kt:585-586`
- Plus ~40 other `runBlocking { getString(...) }` sites across `commonMain`/`androidMain` (grep list in audit notes).

**What is wrong**

The common code calls Compose Resources' suspend `getString(...)` from synchronous functions via `runBlocking`. On Android, resource string lookup may touch resource/asset loading and blocks the calling thread until complete. Most calls are on user-interaction paths (profile pin verification, settings pages, details rendering, player errors) rather than the very first frame, but `ProfileRepository.localizedString` is reachable during profile selection and several formatting helpers can be called from composition-driven code.

**Why it costs**

Blocking the Main thread (and potentially deadlocking if called from a context where Compose Resources needs the main dispatcher) for string retrieval; repeated allocations; hidden sync I/O.

**Minimal fix**

- Pass resolved strings (from `stringResource` in composables) into repositories/helpers instead of localizing inside them; or make the helper functions `suspend` and call from coroutine contexts.
- For Android-only platform code, use `context.getString(R.string...)` (sync, cheap) where Compose Resources localization isn't required, and ensure calls happen off the main thread when they can block.

---

### P2-5. `Theme.kt` recomputes color scheme/typography/tokens on every `NuvioTheme` recomposition

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/Theme.kt:55-65` (`JetBrainsSans`), `:67-186` (`NuvioTypography`, `NuvioTypeTokens`), `:203-223` (`NuvioTheme`)

**What is wrong**

```kotlin
// Theme.kt:203-223
val palette = remember(appTheme, customThemeColors) { ThemeColors.getColorPalette(appTheme, customThemeColors) }
val colorScheme = buildColorScheme(palette, amoled = amoled)
val tokens = defaultNuvioThemeTokens(palette, amoled = amoled, colorScheme = colorScheme)
...
LocalNuvioTypeScale provides NuvioTypeTokens,
...
MaterialTheme(colorScheme = colorScheme, typography = NuvioTypography) { ... }
```
`colorScheme`, `tokens`, `NuvioTypeTokens` (allocates a `NuvioTypeScale` with 11 `TextStyle`s), and `NuvioTypography` (allocates `FontFamily` with 3 `Font` resources + `Typography` with ~9 `TextStyle`s) are rebuilt on every recomposition of `NuvioTheme`. `NuvioTheme` is at the root and recomposes whenever its parameters change (theme/amoled/custom colors) or the content lambda's stability changes — rare, but the allocations are nontrivial and unnecessary.

**Why it costs**

Allocations and resource lookups (`Font(Res.font...)`) on the root recomposition; also providing a new `NuvioTypeScale`/`Typography` instance invalidates consumers reading typography type-scale locals across the tree.

**Minimal fix**

- `remember(appTheme, customThemeColors, amoled)` for `colorScheme`, `tokens`, and type scales:
  ```kotlin
  val colorScheme = remember(palette, amoled) { buildColorScheme(palette, amoled = amoled) }
  val tokens = remember(palette, amoled, colorScheme) { defaultNuvioThemeTokens(...) }
  val typeScale = remember { NuvioTypeTokens }
  val typography = remember { NuvioTypography }
  ```
  Note `Font(...)` composable/Compose Resources should be loaded once (top-level/local provider); hoist `JetBrainsSans` into a remembered provider outside the frequently recomposing scope.

---

### P2-6. Network/background polling and sync collectors that start eagerly

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/network/NetworkStatusRepository.kt:60-90`, `:95-160`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/membership/MemberAccessRepository.kt:38-55`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/watchprogress/WatchProgressSourceCoordinator.kt:330+`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/AppGate.kt:118-124`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainAppContent.kt:548-554`, `:667-715`

**What is wrong**

- `NetworkStatusRepository.ensureStarted()` immediately fires `requestRefresh(force = true)` -> `probeCondition()` which does an HTTPS GET to `https://www.gstatic.com/generate_204` (fallback `cloudflare.com/cdn-cgi/trace`) **and** a probe to each Supabase REST endpoint (`NetworkStatusRepository.kt:95-160`) at startup, before first frame. This is useful for offline detection, but it's an eager network kickoff on the startup critical path; `ensureStarted()` is called both from `AppGate` (`AppGate.kt:120`) and `MainAppContent` (`MainAppContent.kt:550`), though idempotent.
- `MemberAccessRepository.ensureStarted()` launches two infinite coroutines: `combine(AuthRepository.state, refreshGeneration)` and `while (true) { delay(VerificationIntervalMs); refreshIfStale() }` (`MemberAccessRepository.kt:38-55`). The 15-minute loop runs for the process lifetime (expected), but `ensureStarted` is invoked in `AppGate` during startup, triggering `loadAccess` (which reads cached access + network fetch + warms member assets).
- `MainAppContent` `LaunchedEffect(appContentGeneration)` also calls `EpisodeReleaseNotificationsRepository.refreshAsync()` immediately at startup (`MainAppContent.kt:548-551`).
- `MainAppContent` `LaunchedEffect(authState, activeProfileIndex)` starts `SyncManager.pullAllForProfile`, `startPeriodicNuvioSyncPull`, `requestForegroundPull`, `DeviceSessionRegistration.registerIfAuthenticated()`, `UsenetRepository.onAppForegrounded()`, etc. on foreground; these are expected but all compete with startup. No `distinctUntilChanged`/debounce on some auth emissions.

**Why it costs**

Multiple parallel network requests and long-lived periodic jobs start before the UI is ready, consuming CPU/radio/bandwidth and battery during startup. On slow networks they can keep the gate busy (auth/network state changes drive `AppGate`'s `LaunchedEffect(authState, networkStatusUiState.condition, profileState.profiles)` at `AppGate.kt:349` which may re-run `enterProfileGate`/selectProfile — see P0-2).

**Minimal fix**

- Defer non-critical startup probes/refreshes until after first frame (`withFrameNanos`/idle) or after the gate resolves; make `NetworkStatusRepository.ensureStarted` async and don't block UI on it. Keep a single eager probe only if needed for offline launch routing, and reuse its result instead of re-probing.
- Start `EpisodeReleaseNotificationsRepository.refreshAsync()` / member asset warm-up / sync pulls after `initialHomeReady` / gate entered Main (some already are in `LaunchedEffect(authState, activeProfileIndex)` which runs when Main mounts — move to post-first-frame).
- Guard `MemberAccessRepository` 15-minute timer with app foreground (`AppForegroundMonitor`) to avoid wakeups in background.

---

## P3 — Lower priority / smaller wins

### P3-1. Baseline profile coverage and generation gaps

**Files/lines**
- `baselineprofile/src/main/kotlin/com/nuvio/baselineprofile/BaselineProfileGenerator.kt:18-56`, `:63-68`, `:75-80`, `:99-119`
- `androidApp/build.gradle.kts` `baselineProfile { automaticGenerationDuringBuild = false ... }`
- `androidApp/src/main/generated/baselineProfiles/baseline-prof.txt` (present, ~6.9 MB)

**What is wrong**

- The generator only covers: `launchHome()` (startup profile), `homeScroll`, `openHeroDetails`, `openPosterDetails`, `visitTabs` (Search/Library/Profile/Home with one swipe each and fixed `Thread.sleep`). It does **not** cover: profile gate/profile selection screen, offline launch path, Home catalog vertical scroll beyond 6 swipes, Catalog screen, Library list/grid scrolling, Search query/typing/results, Settings pages, Player/Streams screens, Downloads.
- `runJourney` catches all `Throwable` and only logs (`Log.w`), so if UI automation fails (e.g., text localized or "View Details" missing), the profile silently omits those classes; the build still succeeds with an incomplete profile.
- `launchHome()` waits a fixed `Thread.sleep(HOME_SETTLE_MS = 6_000)`; on a slow/offline emulator or with profile gate, this may capture the gate splash instead of Home, yet `maxIterations = 3` proceeds.
- `TARGET_PACKAGE` is hard-coded to `"com.nuviodebug.com"`, which matches the `benchmark` build type (`androidComponents ... applicationId.set("com.nuviodebug.com")`), but only if the generator is run against the benchmark environment; the release package `com.nuvio.app` shares class rules so profiles still apply, but this coupling is fragile. `automaticGenerationDuringBuild = false` means profiles can silently drift as code changes.

**Why it costs**

Missing startup/profile-gate/catalog/player methods remain interpreted/deoptimized, so cold-start and scroll jank regressions are likely on release; silent journey failures make the profile unreliable.

**Minimal fix**

- Add journeys for: cold start through the profile gate (`bypassAppGate=false` or test account with profiles), Catalog/Search/Library vertical scroll, Player open, Settings pages. Use `Rule.collect` with a dedicated `MacrobenchmarkRule` for startup timing.
- Make `runJourney` rethrow on failure (or explicitly fail the test) so CI catches broken profile generation; avoid fixed `Thread.sleep` where possible (use `device.wait(Until.hasObject(...))`).
- Regenerate baseline profiles in CI when benchmark builds are produced (`automaticGenerationDuringBuild = true` for benchmark/release or a scheduled task), and add `baselineProfile` tests that assert generated file freshness.

---

### P3-2. `NuvioLoadingIndicator` and multiple infinite transitions per screen

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/LoadingIndicator.kt:44-84`
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/Shimmer.kt:47-61` (shared skeleton animation; good)
- `AutoSyncSyncedLabel.kt:204-207`, `LibraryDownloadsButton.kt:62-65`, `MemberBrandWordmark.kt:146-150`, `PartyCode.kt:182-186`, `PartyDetails.kt:382-386`, `PartyUi.kt:159-163`, `OpeningOverlay.kt:75-80`, `ProviderFilterRow.kt:109`

**What is wrong**

`NuvioLoadingIndicator` creates a `rememberInfiniteTransition().animateFloat(...)` whenever `active` (default `LocalScreenActive`, true on active screen). Multiple loading indicators on one screen (e.g., streaming panels, details loading, downloads) each own an independent infinite animation running at display refresh (compose animation frames). Unlike skeletons, they don't share a single progress animation (contrast `Shimmer.kt`'s shared `SkeletonAnimation` with consumer counting, which is a good pattern). The Other `rememberInfiniteTransition`s are generally scoped to small UI (badges, party code, opening overlay) and guarded by visibility, so lower impact.

**Why it costs**

Each indicator drives recomposition/draw invalidation every frame while visible; several simultaneous indicators (plus shimmer) add frame work. Minor compared to startup items, but easy to improve.

**Minimal fix**

Share one `infiniteRepeatable` progress via a CompositionLocal animation provider (like `SkeletonAnimationProvider`) or derive the indicator arc from a single `rememberInfiniteTransition` hoisted to the loading container; keep `active` gating.

---

### P3-3. `NetworkStatusRepository` probes the public internet/Supabase on every startup regardless of cached state, and uses `AddonHttpClient` resource

Covered under P2-6. Optional additional note: probe timeouts `REQUEST_TIMEOUT_MS = 4_500L` with sequential `probePublicInternet()` then Supabase endpoints (`NetworkStatusRepository.kt:119-145`): worst case nearest 4.5s + N×4.5s if offline, though it runs on Default scope and doesn't block UI directly — it keeps `NetworkCondition.Checking/Unknown` which gates offline launch routing and `HomeScreen` offline handling. Consider racing with network callback/cached state.

---

### P3-4. `ArtworkBackdrop` has an unsynchronized global `backdropCache` and global `backdropScrim`

**Files/lines**
- `composeApp/src/commonMain/kotlin/com/nuvio/app/core/ui/ArtworkBackdrop.kt:48-68`

**What is wrong**

`backdropCache` is a process-global `linkedMapOf<String, ImageBitmap>()` mutated from `LaunchedEffect` coroutines (which resume on Main after `withContext(Dispatchers.Default)`), capped at 8 entries. Memory is small (128px thumbnails) but the cache is never cleared on profile switch/memory pressure and keys are URLs (potential retention of stale artwork). Not a correctness blocker.

**Minimal fix**

Bound and clear via an LRU/`LruCache`, clear on profile change/`onTrimMemory`, and synchronize/ensure mutations happen on Main only.

---

### P3-5. Miscellaneous recomposition/allocation overhead in navigation bar and list rows

- `composeApp/src/commonMain/kotlin/com/nuvio/app/MainTabsDestination.kt:102-130`: `floatingNavigationItems = listOf(FloatingNavigationItem(...))` with inline lambdas + multiple `stringResource` calls built on every recomposition of `MainTabsDestination`; each `FloatingNavigationItem` has `content` lambda. Wrap in `remember` keyed on selectedTab/initialHomeReady/titles or extract items with stable params.
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/library/LibrarySavedContent.kt:192-210`: `items(items = projection.entries.chunked(columns), key = { rowEntries -> val firstEntry = rowEntries.first(); "library-vertical:${firstEntry.item.type}:${firstEntry.item.id}" })` recomputes `chunked(columns)` on every composition of the lazy scope and keys each row by the first item's id — when an item is inserted/removed at the top of a library list, all chunk row keys shift, causing the whole grid to re-key, re-create `remember(rowEntries, posterPattern)` resolved items, and `animateItem` fade/placement churn on every row. Remember chunking (`remember(projection.entries, columns)`), and use a stable row key that doesn't shift (e.g., chunk index + first item id, or key per item inside a `LazyVerticalGrid` with `items`).
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/HomeScreen.kt:177`/`HomeCatalogSection.kt:80`: `key = { item -> item.stableKey() }` is a newly allocated lambda each recomposition passed to `NuvioShelfSection`; remember it or make it a top-level function reference (`::stableKey`).
- `composeApp/src/commonMain/kotlin/com/nuvio/app/features/home/components/HomePosterCard.kt:85-92`: `WatchingState.isPosterWatched(watchedKeys, item, fullyWatchedSeriesKeys)` runs for each item on every recomposition (it was already computed per row for the whole section in HomeScreen? `resolveWatchedBadgesBulk` is separate). Precompute watched boolean per item when building section entries and pass it down.

---

## Notable positives (avoid "fixing" these)

- `MainAppContent` uses `collectMappedAsState` with `map(...).distinctUntilChanged()` for several flows (`networkCondition`, `serversRevision`, `completedDownloads`, `streamAutoPlayEnabled`, `activeProfileIndex`, `librarySourceMode`, `showLibraryBadge`), narrowing recomposition. Keep this pattern and extend it to the other flows.
- `Shimmer.kt` uses a single shared `SkeletonAnimation` with consumer counting and stops the infinite animation when no skeleton is active (`SkeletonAnimationConsumer`), conditioned on `LocalScreenActive` — good model for other animations.
- Most Lazy lists do specify stable `key`s, including duplicate-safe handling via `withDuplicateSafeLazyKeys` (`SearchScreen.kt:379`, `LibraryScreen.kt:706,1269`, `MetaDetailsScreen.kt:2267`, `DetailCastSection.kt:73`, `DetailSeriesContent.kt:757`, Home skeleton/empty items). The remaining key issue is the recomputation cost (P1-5) and the chunked library rows (P3-5), not missing keys.
- `HomeHeroSection` parallax/scale is done in `graphicsLayer {}` lambdas reading state, so scroll offsets invalidate draw/layer without recomposing the whole hero tree (except `visiblePages` list construction and auto-scroll page changes).
- Most Compose state collection uses `collectAsStateWithLifecycle`; the non-lifecycle exceptions are concentrated in card settings composables (P1-4) and a handful of others.
- `configChanges` on all launcher/MainActivity activities includes `screenSize|smallestScreenSize|screenLayout|orientation`, avoiding activity recreation on rotation/size changes (good for both startup and memory).

---

## Suggested verification / follow-up measurements

1. Add a macrobenchmark `StartupTimingMetric` + `FrameTimingMetric` for cold start (with baseline profile on/off) and for Home scroll, profile switch, and Home idle (to capture hero auto-scroll and backdrop analysis).
2. Use Compose compiler metrics (`-PcomposeCompilerReports=true` already wired in `composeApp/build.gradle.kts` `composeCompiler { reportsDestination = ... }` when `composeCompilerReports=true`) to find unstable parameters (`HomePosterCard`, `NuvioShelfSection`, `HomeCatalogRowSection`, `MainAppContent`) and count restartable/skippable functions before/after fixes.
3. Add strict-mode `SharedPreferences` disk-read logging (`StrictMode.ThreadPolicy.Builder().detectDiskReads().penaltyLog()`) on debug builds for one startup run; expect it to flag the P0/P1 sites above directly.
4. Profile `MainActivity.onCreate` with Perfetto/Android Studio CPU profiler to quantify the 63 `getSharedPreferences` + `AndroidDownloadStore.load()` + `SentryAndroid.init` cost.
5. Check `adb shell dumpsys meminfo com.nuvio.app` before/after visiting all tabs to quantify `RootTabHost` retained memory, and after removing `largeHeap` to see peak heap.

---

## Audit notes

- Read-only inspection; no source files were modified and no Gradle tasks/APKs were built or run.
- Working tree at time of audit: clean (HEAD `6ae08514`).
- All `file:line` references are relative to repository root `C:/Users/ersi/Projects/NuvioMobile`.
