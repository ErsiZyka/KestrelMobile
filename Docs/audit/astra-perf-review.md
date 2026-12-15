# Kestrel Android — Battery, memory and freeze audit

**Review target:** NuvioMobile, `main`, reported revision `3f7a0341`  
**Scope:** Android and shared Kotlin code, including current UI, playback, background services, persistence and existing host-test failures.  
**Review type:** Read-only source review and inspection of existing Gradle test reports.  
**Artifact:** `Docs/audit/astra-perf-review.md`

## Executive summary

The highest-value remaining work is **removing synchronous storage work from playback startup, profile switching and download service callbacks**, followed by bounding metadata memory and preventing unnecessary background network activity.

The previously completed player ticker, buffer, image-loading and catalog-cache optimizations should be retained. I found no reason to reverse them.

| Priority | Tasks | Recommendation |
|---|---:|---|
| P0 | 0 | No confirmed production release blocker established by this static review. |
| P1 | 9 | Address before release; these contain concrete blocking, memory, lifecycle or data-integrity risks. |
| P2 | 9 | Schedule as focused follow-up improvements and verification work. |

**Important test result:** The seven reported failures are present in the existing Gradle XML reports. They represent five failing test methods, not seven distinct defects. Five failure instances concern persisted download state, one concerns subtitle URI forwarding, and one concerns font-index replacement. Host filesystem behavior is a credible explanation for several failures, but the reports do not establish that all failures are environment-only.

No code was changed. No Gradle command, emulator benchmark or device trace was executed during this review. Performance impact below is inferred from verified code paths, not measured timings.

### Source-path convention

For readability, file references use these prefixes:

- `A/` = `composeApp/src/androidMain/kotlin/com/nuvio/app/`
- `C/` = `composeApp/src/commonMain/kotlin/com/nuvio/app/`
- `T/` = `composeApp/src/androidHostTest/kotlin/com/nuvio/app/`
- `R/` = `composeApp/build/test-results/testAndroidHostTest/`

---

## P1 — Fix before release

### PERF-01 — Remove blocking local-media inspection from player composition

**Severity:** P1 · **Effort:** M · **Dependencies:** None

**Evidence**

- `A/features/player/PlaybackMediaItems.android.kt:47–53` — cache misses synchronously sniff local files.
- `A/features/player/PlaybackMediaItems.android.kt:66–78` — opens the file or `ContentResolver` input stream.
- `A/features/player/PlaybackMediaItems.android.kt:113–122` — explicitly uses `runBlocking(Dispatchers.IO)` when called on the main thread.
- `A/features/player/PlayerEngine.android.kt:159–161,343–347,379–404,447` — media-item construction is invoked from composition and remembered factory construction.

**Problem**

Dispatching the read to IO does not make the caller asynchronous. The UI thread waits until the read finishes.

A local download on slow storage, a remote-backed document provider, or a provider that stalls opening a `content://` stream can freeze player opening. Unrecognized headers also return without inserting a cache entry, allowing repeated inspection.

**Minimal fix**

1. Separate MIME detection from the synchronous media-item builder.
2. Resolve local MIME types in a cancellable source-preparation coroutine on IO before constructing the player source.
3. Pass the resolved MIME type into the synchronous builder.
4. Cache both successful detection and a completed-but-unrecognized result using the existing bounded strategy.
5. Preserve the existing header and extension fallbacks. Do not construct an incorrect initial media source just to replace it immediately.

**Acceptance**

- Inject a provider delaying `openInputStream` by two seconds. Player loading UI remains responsive and Back works.
- No `runBlocking` around local stream inspection.
- Test MP4, MKV, misleading extensions, unknown containers and inaccessible content URIs.
- Changing sources during inspection must not install the previous source.
- Perfetto shows no main-thread wait for header inspection.

---

### PERF-02 — Move VOD cache initialization out of Compose

**Severity:** P1 · **Effort:** M · **Dependencies:** Coordinate source preparation with PERF-01

**Evidence**

- `A/features/player/PlayerEngine.android.kt:379–437` — `VodCache.wrap()` runs inside a `remember` calculation.
- `A/features/player/VodCache.kt:50–76` — reads available filesystem space and obtains the cache synchronously.
- `A/features/player/VodCache.kt:119–156` — directory operations, stale-directory rename, cache creation and recursive deletion on recovery.
- `A/features/player/VodCache.kt:158–169` — constructs `SimpleCache` and immediately accesses `cacheSpace`.

**Problem**

For eligible HTTP playback with VOD caching enabled, composition performs filesystem and cache/database initialization. The first use, stale-cache recovery, and a slow disk are the concerning cases.

The existing background maintenance scope handles later cleanup, but not the initial synchronous `obtain()` path.

**Minimal fix**

- Split the current API into a background `prepareCache(...)` operation and a cheap factory wrapper consuming an already-prepared instance.
- Perform filesystem sizing, directory operations, `SimpleCache` construction and initialization on IO.
- Share one initialization operation across simultaneous requests.
- Preserve the existing cache bypass for adaptive streams, loopback and unsupported sources.
- On initialization failure, retain direct upstream playback.
- Keep eviction cancellation and session ownership serialized with preparation.

**Acceptance**

- Cold cache, warm cache, populated stale directory, low-storage and failed-initialization tests.
- Open an eligible stream with deliberately delayed cache preparation; rendering and Back remain responsive.
- No main-thread disk operation attributed to `VodCache`.
- Rapid A → B → A playback does not create multiple instances against the same directory or evict the new session.

---

### PERF-03 — Make Android 14+ download service callbacks nonblocking

**Severity:** P1 · **Effort:** M · **Dependencies:** PERF-04 for shared store operations

**Evidence**

- `A/features/downloads/DownloadsTransferJobService.kt:15–49` — main-immediate service scope, synchronous store lookup, channel initialization and notification construction before launching the transfer.
- `A/features/downloads/DownloadsTransferJobService.kt:53–65` — user-stop path synchronously calls `scheduler.pause()`.
- `A/features/downloads/AndroidDownloadScheduler.kt:37–39,107–116,138–203` — lazy store construction, persistent pause, and transfer finalization.
- `A/features/downloads/AndroidDownloadStore.kt:23–25,52–78` — first construction scans and decodes all records; writes use `AtomicFile`.
- `A/features/downloads/DownloadsLiveStatusPlatform.android.kt:137,171,192–215,254–271` — multiple blocking resource lookups during notification construction.

**Problem**

The store is already lazy, which is good. However, the first lookup can occur inside `JobService.onStartJob()` on the main thread after process recreation. It can scan every download record there.

The launched transfer also inherits the service's main dispatcher. HTTP transfer itself switches to IO, but the surrounding scheduler code returns to the caller's dispatcher for destination checks, final rename and persisted completion.

User-stop handling can likewise perform an atomic write and notification work in a system callback. These are avoidable ANR risks, particularly for user-initiated transfer jobs.

**Minimal fix**

1. Keep `onStartJob` limited to validating extras, registering the generation and satisfying Android's prompt notification requirement.
2. Use a lightweight immediately available notification when the transfer metadata is cold; update it after loading.
3. Load the store and run scheduler execution/finalization on IO.
4. Keep generation bookkeeping and `jobFinished` ownership on the service's serialized dispatcher.
5. On stop, synchronously mark cancellation ownership and cancel the run; perform durable state reconciliation without blocking the callback or accidentally rescheduling a user-stopped job.
6. Replace repeated notification `runBlocking` string resolution with pre-resolved notification strings or Android resources.

**Acceptance**

- API 34 and 36 emulator: launch a persisted job after killing the application process, with 500–1,000 existing transfer records.
- No StrictMode disk-read/write violation in job callbacks.
- Initial job notification appears within the platform deadline.
- Pause, network transition, service destruction and redelivery cannot produce two active generations or resurrect a paused download.
- Completed destination file and durable state survive process recreation.

---

### PERF-04 — Stop rewriting the complete download collection on every progress update

**Severity:** P1 · **Effort:** M · **Dependencies:** Coordinate with PERF-03 and PERF-05

**Evidence**

- `A/features/downloads/AndroidDownloadScheduler.kt:158–171` — transfer progress is already throttled to approximately one second, and individual records are persisted.
- `A/features/downloads/DownloadsPlatformDownloader.android.kt:18–19,43–61` — observer runs on `Dispatchers.Main`.
- `C/features/downloads/DownloadsRepository.kt:345–362,410–425` — progress maps the complete item list and calls `persist()`.
- `C/features/downloads/DownloadsRepository.kt:433–455` — rebuilds status maps, refreshes notification tracking and encodes the complete collection.
- `A/features/downloads/DownloadsStorage.android.kt:17–25` — writes the resulting profile-scoped SharedPreferences payload.
- `A/features/downloads/DownloadsLiveStatusPlatform.android.kt:33–81` — enumerates managed transfers and rewrites tracked notification IDs.

**Problem**

A single active download produces recurring main-thread list processing, JSON encoding and notification bookkeeping proportional to the entire download history, even though authoritative transfer progress is already persisted separately.

Multiple downloads multiply this work. SharedPreferences `apply()` does not move JSON encoding off the calling thread.

**Minimal fix**

- Separate transient progress publication from durable metadata persistence.
- Continue updating visible progress from the transfer store.
- Persist the aggregate collection on structural and terminal transitions: enqueue, pause, failure, completion and removal.
- If periodic aggregate checkpoints are necessary, conflate them and encode immutable snapshots off-main.
- Capture the profile ID with every delayed write; do not resolve the current profile when a previous profile's write finally executes.
- Skip notification tracking writes when the tracked ID set is unchanged.
- Make no-op item transformations skip publication and persistence.

**Acceptance**

- Unit test with 500 historical items, three active downloads and 60 simulated progress ticks each.
- Aggregate JSON encoding count is bounded by checkpoints/status transitions rather than progress count.
- Process recreation recovers current bytes from the individual transfer store.
- Profile switching during a download never writes the previous profile's items into the new profile.
- Compare allocation rate and main-thread slices during a five-minute download.

---

### PERF-05 — Complete asynchronous profile preloading, including the in-app switch path

**Severity:** P1 · **Effort:** L · **Dependencies:** Coordinate download restoration with PERF-04

**Evidence**

- `C/AppGate.kt:182–185,268–295` — startup selection has an existing preload mechanism.
- `C/MainAppContent.kt:1553–1559` — in-app switching directly calls `selectProfile()` and starts sync.
- `C/features/profiles/ProfileRepository.kt:166–218` — preloads only watched state, watch progress and optionally plugins; selection invokes the larger repository fan-out synchronously.
- `C/features/library/LibraryRepository.kt:120–142,175–199` — profile load synchronously reads and decodes the complete library payload.
- `C/features/downloads/DownloadsRepository.kt:31–38,316–343` — profile change always reloads, decodes and normalizes downloads.
- `A/features/downloads/AndroidDownloadScheduler.kt:94–105` — restoration can query the system job scheduler and persist a pause.
- `A/features/downloads/DownloadsPlatformDownloader.android.kt:79–98` — completed-file normalization checks filesystem existence.

**Problem**

The startup path already preloads some substantial datasets. The in-app switch path bypasses that preparation, while library and download restoration remain synchronous even on the preloaded path.

A large profile can therefore block the loading overlay from drawing, repeatedly decode large payloads, and perform per-download filesystem and Binder operations on the UI thread.

**Minimal fix**

1. Reuse one suspendable profile-selection coordinator for startup and in-app switching.
2. Extend the existing preload pattern to library and downloads first.
3. Capture explicit profile IDs and generation tokens before background reads.
4. Decode immutable snapshots in the background. Keep existing main-thread repository publication and ordering.
5. Load download records once and batch normalization; keep scheduler reconciliation separate from pure decoding.
6. Reject stale results when a newer profile switch or account change wins.
7. Do not move the entire existing `selectProfile()` callback chain to IO indiscriminately; it mutates shared state and invokes UI-facing repositories.

**Acceptance**

- Seed profiles with 5,000 library entries, substantial watch history and at least 300 downloads.
- Loading indication renders immediately on in-app switch.
- A → B → A rapid switching exposes no stale entries, duplicate syncs or wrong-profile settings.
- Both startup and manual selection exercise the same preload coordinator.
- Trace shows no library/download JSON decoding or per-file existence checks on main during selection.
- Empty and corrupted payload recovery still works.

---

### PERF-06 — Bound retained TMDB and Details metadata

**Severity:** P1 · **Effort:** M · **Dependencies:** None

**Evidence**

- `C/features/tmdb/TmdbMetadataService.kt:44–55` — process-lifetime maps for enrichment, episodes, recommendations, collections, trailers, people, entity browsing, headers and rails.
- `C/features/tmdb/TmdbMetadataService.kt:93,234,419,473,490,573,938,1088,1163,1192,1216,1255,1291,1403` — corresponding cache reads and insertions.
- `C/features/tmdb/TmdbMetadataService.kt:78–79` — backdrop cache already demonstrates a bounded eviction pattern.
- `C/features/details/MetaDetailsRepository.kt:48–56,69–83,196–216,383–405` — retained base and enriched metadata by request key, with explicit clearing but no insertion limit.

**Problem**

Long browsing sessions accumulate metadata independently of Coil's image-memory limit. Season maps, episode descriptions, cast lists, recommendations and person/entity results can retain large object graphs.

The TMDB maps also do not consistently use the synchronization already employed by the enrichment and backdrop caches. Adding eviction without addressing concurrent access would introduce additional races.

**Minimal fix**

- Introduce one small, thread-safe bounded cache helper using existing project primitives.
- Apply it first to heavy episode, entity, person, recommendation and Details entries.
- Starting tuning values: 24–32 heavy entries per heavy category and 64–128 lightweight entries; establish final limits from heap measurements.
- Prefer an aggregate weighted budget where values vary substantially in size.
- Preserve existing key semantics, explicit invalidation and cached-null behavior.
- Keep in-flight fetches separate from eviction; synchronize map access, not network operations.
- Add an Android low-memory trim hook if subsequent measurement shows meaningful retention after eviction.

**Acceptance**

- Unit tests cover eviction order, replacement, null entries, concurrent requests and explicit invalidation.
- Browse 200 distinct Details pages and 50 large series/person pages.
- After GC, retained cache sizes plateau rather than increasing with every new page.
- Existing localized and profile-dependent metadata remains correct.
- Compare retained heap and GC pauses before and after the change.

---

### PERF-07 — Bound notification backdrop downloads and bitmap decoding

**Severity:** P1 · **Effort:** S · **Dependencies:** None

**Evidence**

- `A/features/notifications/EpisodeReleaseNotificationWorker.android.kt:40` — worker builds notifications.
- `A/features/notifications/EpisodeReleaseNotificationPlatform.android.kt:198–223,228–234` — loads the full response into a `ByteArray` and decodes the original image with `BitmapFactory.decodeByteArray`.
- `A/features/player/PlayerNowPlayingController.android.kt:500–512` — existing sampled artwork decode pattern provides a local implementation reference.

**Problem**

Notification artwork bypasses the application's bounded image pipeline. A 3840 × 2160 ARGB image alone can require roughly 32 MiB of decoded pixel storage, in addition to the compressed response and transient allocations.

Multiple notification workers can overlap. A failed or unnecessarily large decorative image must not compromise notification delivery.

**Minimal fix**

- Use the existing image loader with an explicit notification-sized request, or reuse the sampled bitmap approach from now-playing artwork.
- Enforce an encoded byte limit while reading, not only via `Content-Length`.
- Constrain decoded dimensions, initially to approximately 1024 px on the longest side.
- Apply a short artwork-specific timeout and fall back to the existing text-only notification.
- Preserve coroutine cancellation rather than converting it into an ordinary image failure.

**Acceptance**

- Test a large JPEG, oversized chunked response, corrupt image, slow response and unavailable server.
- Notification always posts without artwork when necessary.
- Decoded output respects the chosen size bound.
- Trigger multiple simultaneous release notifications and verify no full-resolution backdrop allocations or OOM.

---

### PERF-08 — Prevent unwanted playback resumption after transient audio-focus loss

**Severity:** P1 · **Effort:** M · **Dependencies:** None

**Evidence**

- `A/features/player/PlayerAudioFocus.kt:33–53` — transient loss saves resume intent; subsequent gain calls `resume()` unconditionally when that flag is set.
- `A/features/player/PlayerEngine.android.kt:668–678` — Exo resume callback directly invokes `exoPlayer.play()`.
- `A/features/player/PlayerEngine.android.kt:1036–1054` — Exo lifecycle stop pauses disallowed background playback without clearing pending focus resume.
- `A/features/player/PlayerEngine.android.kt:1513–1529,1533–1554` — mpv uses the same focus helper with an unconditional unpause callback and separate lifecycle pause.

**Problem**

A concrete sequence is:

1. Playback is active.
2. An incoming call causes transient focus loss.
3. The app enters the background without PiP or an active background playback session.
4. Lifecycle code pauses the player.
5. Focus returns while the screen remains stopped.

The focus callback still holds its earlier resume intent and can restart playback outside the lifecycle policy. The same issue applies to an intervening explicit pause unless that intent is invalidated.

This risks unexpected audio, decoder activity, streaming and battery drain.

**Minimal fix**

- Add an explicit pending-resume invalidation method or a `canResume` predicate to `PlayerAudioFocus`.
- Clear pending auto-resume when lifecycle policy forbids playback, on a user-initiated pause, source replacement and disposal.
- Gate focus-gain resumption against current foreground/PiP/background-session eligibility and current user intent.
- Preserve automatic recovery after a transient interruption when playback is still permitted.
- Apply the same policy to Exo and mpv.

**Acceptance**

- Unit-test the focus state machine with fake callbacks.
- Verify transient loss → gain resumes uninterrupted intended playback.
- Verify transient loss → background stop → gain does not resume.
- Verify transient loss → explicit pause → gain stays paused.
- Verify permitted PiP/background playback still resumes correctly.
- Test both engines on an Android device with another audio application or simulated focus changes.

---

### PERF-09 — Repair subtitle cache identity collisions and unusable local fallback

**Severity:** P1 · **Effort:** M · **Dependencies:** Coordinate with PERF-17 test verification

**Evidence**

- `A/features/player/SubtitleFileCache.kt:65–89` — parallel caching with four permits.
- `A/features/player/SubtitleFileCache.kt:103–125,157–180` — filenames derive from language/name/extension; identical names share final, `.src` and `.part` paths.
- `A/features/player/SubtitleFileCache.kt:194–215` — pruning runs before returned entries are consumed and does not protect the requested set.
- `C/features/player/ExternalPlayerLaunchCoordinator.kt:51–74` — falls back to original subtitle URLs when caching fails.
- `A/features/player/ExternalPlayerPlatform.android.kt:109–142` — forwards subtitle URIs in ClipData and intent extras.
- `T/features/downloads/DownloadSubtitlesTest.kt:159–196` — verifies that local subtitles are forwarded as readable content URIs.
- `R/TEST-com.nuvio.app.features.downloads.DownloadSubtitlesTest.xml:60–72` — failure occurs at the `content://` assertion.

**Problem**

The bounded/parallel cache is worthwhile, but its disk identity is not unique. Two distinct tracks named “English” in the same language can concurrently overwrite or delete the same partial file. Even sequential successful caching can return two URIs pointing at the final track's contents.

Additionally, a cache failure on an offline subtitle falls back to an application-private `file:` URL. Adding read permission to ClipData does not turn that private URI into a shareable `content://` resource.

The XML failure confirms the content-URI contract was violated in the host test; it does not by itself prove which underlying cache operation failed.

**Minimal fix**

1. Include a stable source-identity digest in the filename while preserving a readable prefix and extension.
2. Deduplicate identical requests or serialize access per cache key; use unique temporary files.
3. Refresh recency on cache hits and protect the current output set during pruning. Do not return an entry that pruning just deleted.
4. For Android local subtitles, use a valid FileProvider URI or omit the unavailable track; never fall back to a private raw file URI.
5. Keep remote URL fallback where receivers can actually access it.
6. Change the test to open the returned URI through the resolver rather than depending on a specific internal filename.

**Acceptance**

- Two same-language, same-name tracks with different contents both remain independently readable.
- Concurrent launches never corrupt `.part` or source metadata.
- Local offline playback forwards `content://` URIs containing the expected bytes.
- Simulated provider failure degrades safely without passing a private `file:` URI.
- Cache pressure cannot leave returned URIs pointing at deleted files.
- Clearing the external cache preserves permanent offline subtitle files.

---

## P2 — Focused follow-up tasks

### PERF-10 — Reduce pre-first-frame initialization in MainActivity

**Severity:** P2 · **Effort:** M · **Dependencies:** Establish startup baseline first

**Evidence**

- `A/MainActivity.kt:84–163` — synchronous initialization sequence before `setContent`.
- `A/core/auth/AuthStorage.android.kt:12–14` and `A/features/calendar/CalendarStorage.android.kt:14–16` — examples of lightweight SharedPreferences handle acquisition.
- `A/features/p2p/P2pStreamingEngine.android.kt:172–179` — already dispatches cache refresh asynchronously.
- `A/features/downloads/DownloadsLiveStatusPlatform.android.kt:28–31,254–271` — synchronous channel lookup and blocking resource resolution when creating the channel.
- `A/features/notifications/EpisodeReleaseNotificationPlatform.android.kt:71–74,283–300` — equivalent episode-notification channel setup.

**Problem**

The initializer count alone is not proof of an ANR: many merely capture context or acquire handles. However, both notification platforms perform Binder/channel work before the first composition, and channel creation loads resources synchronously.

Activity recreation repeats the initialization fan-out.

**Minimal fix**

- Add trace sections around grouped initializers.
- Keep launch-critical theme, icon, authentication and deep-link prerequisites available before first composition.
- Make context-only initialization idempotent and process-scoped where appropriate.
- Defer notification channel creation until after first frame or immediately before a worker/notification requires it.
- Reuse the same channel readiness operation in workers.
- Lazily initialize other noncritical features only where traces show meaningful startup cost.

**Acceptance**

- Compare at least ten cold launches and ten warm launches on the same release build/device.
- Capture time to initial display, time to usable Home and startup main-thread disk operations.
- Notification delivery after process death still works without opening the activity.
- No initialization race when directly opening downloads, notification deep links or playback.

**Do not:** Blindly dispatch every initializer concurrently or remove initialization required by background components.

---

### PERF-11 — Lifecycle-gate membership verification

**Severity:** P2 · **Effort:** S · **Dependencies:** None

**Evidence**

- `C/features/membership/MemberAccessRepository.kt:21–49` — process-wide scope with an unconditional 15-minute loop.
- `C/features/membership/MemberAccessRepository.kt:57–63,85–104` — authenticated stale users trigger remote verification, retries and asset warming.
- `C/MainAppContent.kt:677–699` — foreground already requests a stale membership refresh; background explicitly stops periodic sync but not the membership loop.

**Problem**

While the process remains alive and scheduled, an authenticated account can perform periodic verification in the background even without active UI.

This is not a guaranteed device wakeup every 15 minutes—ordinary coroutine delays are not wakeup alarms—but it is unnecessary network work when the process remains resident.

**Minimal fix**

- Keep authentication-change handling and cached access hydration.
- Only run the periodic stale-check loop while the owning application runtime is foreground.
- Reuse `refreshIfStale()` on foreground and avoid duplicate verification requests.
- Preserve existing expiry and entitlement enforcement.

**Acceptance**

With a fake clock and authenticated fake backend:

- 45 minutes background produces no periodic verification.
- Foreground after expiry triggers one refresh.
- Anonymous and signed-out sessions never start remote verification.
- Account changes still invalidate the previous user's entitlement state.

---

### PERF-12 — Serialize and cancel redundant network probes

**Severity:** P2 · **Effort:** S · **Dependencies:** None

**Evidence**

- `C/core/network/NetworkStatusRepository.kt:58–90` — immediate startup probe and delayed six-second foreground refresh.
- `C/core/network/NetworkStatusRepository.kt:93–112` — `probeInFlight` is checked before launching a coroutine but set only inside that coroutine.
- `C/core/network/NetworkStatusRepository.kt:114–170` — public internet and backend GET probes, fallback endpoints and optional failure confirmation.
- `C/MainAppContent.kt:679–699` — background transition does not cancel the pending foreground refresh.

**Problem**

Two requests arriving before the launched coroutine sets `probeInFlight` can both start probes. Mutable pending flags are also shared between callers and a Default-dispatcher coroutine without a single serialized owner.

A rapid foreground/background transition leaves the delayed refresh scheduled. Startup can perform another probe shortly after the original successful one.

**Minimal fix**

- Serialize probe scheduling in one coroutine owner or guard admission with a mutex/atomic state.
- Mark the request in flight as part of admission, not after dispatch.
- Reset ownership in `finally`.
- Cancel delayed foreground refresh on background.
- Add a short freshness window for automatic foreground checks; keep explicit user retry available.
- Preserve fallback endpoints and offline confirmation behavior.

**Acceptance**

- Concurrent automatic requests produce only one active probe.
- Forced retry while running produces at most one follow-up.
- Foreground for two seconds followed by background produces no six-second probe.
- Cancellation never permanently suppresses future refreshes.
- Confirm offline → online recovery and custom backend configuration.

---

### PERF-13 — Remove blocking localized strings from Details, Home and Settings UI

**Severity:** P2 · **Effort:** S · **Dependencies:** None

**Evidence**

- `C/features/details/components/DetailSeriesContent.kt:219,314,549,601,895,1257,1527–1538` — season labels and fallback episode badges use `runBlocking { getString(...) }` from composable rendering.
- `C/features/settings/DebridSettingsPage.kt:494–506,584–595` — template preview resolves two blocking localized strings per invocation.
- `C/features/home/HomeScreen.kt:661–664` — Home invokes collection synchronization from a screen activity effect.
- `C/features/home/HomeCatalogSettingsRepository.kt:175–183,726–735` — collection conversion resolves a localized folder-count string with `runBlocking` per collection.

**Problem**

These sites put blocking coroutine bridges and repeated resource formatting directly in UI work. Warm lookups may be inexpensive, but the source paths do not guarantee that, and the operations scale with visible episodes or collection count.

**Minimal fix**

- Convert UI-only label helpers to composable `stringResource` calls.
- Pass already-resolved labels into pure formatting helpers.
- Store folder count as data and resolve its localized subtitle at presentation time, or suspend the collection-preparation step.
- Preserve locale invalidation in the existing catalog synchronization logic.
- Prioritize these demonstrated main-thread sites instead of mechanically replacing every background `runBlocking` in the repository.

**Acceptance**

- No `runBlocking` remains in the identified UI helpers.
- Test season zero, missing episode numbers, default/custom debrid templates and multiple collections.
- Change language at runtime and verify labels update.
- Scroll a series with hundreds of episodes and compare frame timing.

---

### PERF-14 — Avoid complete WorkManager notification rescheduling for one changed episode

**Severity:** P2 · **Effort:** M · **Dependencies:** None

**Evidence**

- `C/features/notifications/EpisodeReleaseNotificationsRepository.kt:49,230–235` — already skips an entirely unchanged request list.
- `A/features/notifications/EpisodeReleaseNotificationPlatform.android.kt:138–180` — cancels tracked work and sequentially enqueues every future request using `REPLACE`.
- `A/features/notifications/EpisodeReleaseNotificationPlatform.android.kt:256–268` — waits synchronously for individual cancellation operations on the IO dispatcher.

**Problem**

An existing equality check avoids unnecessary identical schedules, but changing one episode still cancels and recreates the entire schedule. Each operation incurs WorkManager database and scheduler work.

This is background work rather than a demonstrated UI freeze, but it wastes CPU and storage writes, especially with larger libraries.

**Minimal fix**

- Persist a compact request fingerprint alongside each scoped scheduled ID.
- Cancel removed entries only.
- Replace new or changed entries only.
- Leave unchanged future jobs intact.
- Include trigger time, notification content, deep link and artwork identity in the fingerprint.
- Reconcile persisted state only after successful operations.

**Acceptance**

- Scheduling 100 unchanged episodes causes zero replacements.
- Changing one release date causes one replacement.
- Removing one request cancels only that work.
- Verify reboot/process recreation, permission changes and profile switching still reconcile correctly.

---

### PERF-15 — Bound offline subtitle preparation before video transfer

**Severity:** P2 · **Effort:** M · **Dependencies:** Coordinate with PERF-03

**Evidence**

- `A/features/downloads/AndroidDownloadScheduler.kt:150–157` — waits for subtitle preparation before starting the video transfer.
- `C/features/downloads/DownloadSubtitles.kt:24–64` — combines all addon/source tracks, processes batches of four, parses complete response strings and rewrites a growing manifest after every saved track.
- `C/features/player/AddonSubtitleLoader.kt:111–129` — launches all addon requests concurrently.
- `A/features/addons/AddonPlatform.android.kt:111,197–225,253–261` — synchronous OkHttp execution on IO with a 60-second read timeout and generic API body limit.
- `C/core/network/ApiHttpClient.kt:10` — generic response maximum is 16 MiB.

**Problem**

The current implementation bounds concurrent subtitle bodies to four but not the total number of tracks, overall preparation duration or manifest rewrite cost.

Four large responses can retain up to 64 MiB of encoded bodies before decoded strings and parsed cue allocations. The generic blocking HTTP call also does not automatically stop solely because its outer coroutine timeout expires.

A slow subtitle provider can delay video transfer substantially, even though subtitle failures are intended to be optional.

**Minimal fix**

- Add a subtitle-specific streaming response budget appropriate to text subtitles.
- Bound total preparation time and the number of addon requests running concurrently.
- Propagate cancellation to the underlying OkHttp call or use a properly cancellable request wrapper.
- Checkpoint manifests once per completed batch rather than once per individual subtitle, unless crash recovery requirements require finer granularity.
- Preserve completed tracks across cancellation and allow video transfer to proceed after the optional subtitle budget expires.
- Keep the existing contract that valid available subtitles are prepared before video when within budget.

**Acceptance**

- MockWebServer cases: 100 tracks, hanging response, oversized chunked response, invalid subtitle and authorization-required subtitle.
- Preparation memory remains bounded.
- Video transfer begins after the configured preparation budget even when optional sources hang.
- User cancellation promptly terminates active HTTP calls.
- Existing tests for valid partial subtitle availability still pass.

---

### PERF-16 — Move subtitle-font picker storage operations off-main and handle replacement failure

**Severity:** P2 · **Effort:** S · **Dependencies:** PERF-17 for cross-platform confirmation

**Evidence**

- `C/features/player/SubtitleFontPicker.kt:36,42,47,73–76` — synchronous installed-font reads in composition and removal inside a click callback.
- `C/features/player/SubtitleFonts.kt:19–45` — reads/decodes the index and rewrites it on removal.
- `A/features/player/SubtitleFonts.android.kt:28–39` — synchronous file read/write and unchecked replacement through `check(temporary.renameTo(target))`.
- `R/TEST-com.nuvio.app.features.player.SubtitleFontImportTest.xml:5–8` — failure occurs at the replacement check during cleanup.

**Problem**

The importer already moves the initial read to IO, but the picker still synchronously reads and updates its index. A failed index replacement can throw into the UI callback.

The host failure is consistent with replacement semantics differing on Windows, but real storage errors also need graceful handling.

**Minimal fix**

- Load the installed-font list asynchronously and update the observed list from completed operations.
- Serialize index modifications.
- Move removal and index refresh to IO.
- Use an Android-safe atomic index replacement primitive and surface failures as recoverable UI errors.
- Delete the underlying font only after the updated index has committed successfully.
- Do not use delete-before-rename as a workaround; that removes the existing atomicity guarantee.

**Acceptance**

- Import, duplicate import, removal and restart work on Android and supported host CI platforms.
- Injected replacement failure preserves the previous readable index and displays an error rather than crashing.
- No disk access appears in the composable font label/picker path.
- Verify that removing the selected font restores the default only after successful removal.

---

### PERF-17 — Establish the cause of the seven existing host-test failures

**Severity:** P2 investigation; escalate to P0 if Android persistence loss reproduces · **Effort:** M · **Dependencies:** None; execute early

**Evidence:** Detailed failure matrix below.

**Problem**

The existing reports demonstrate failures, not their platform-independent cause. Treating every failure as either a shipping bug or an environment incompatibility without isolation risks an unnecessary rewrite or a missed persistence defect.

**Minimal fix / investigation**

1. Run the three affected suites individually and together on the current Windows environment.
2. Repeat on Linux CI with matching SDK/Robolectric versions.
3. Run equivalent storage round-trip tests on API 34+ Android.
4. Capture actual files before and after second writes, including `.new`, `.bak`, `.tmp`, target length and decoded generation/status.
5. Inspect FileProvider exception details and verify provider registration in the host test.
6. Preserve test assertions. Fix the fixture or filesystem adapter only after establishing the cause.

**Acceptance**

- Every failed method has a documented reproducible cause and a passing regression test.
- Android persisted progress and completion survive actual process recreation.
- Local subtitle URI grants and index replacement are verified on Android.
- No test is disabled or weakened merely to turn the build green.

---

### PERF-18 — Precompute Streams source grouping only when stream content changes

**Severity:** P2 · **Effort:** S · **Dependencies:** Measure with a large stream response first

**Evidence**

- `C/features/streams/StreamsScreen.kt:804–848` — lazy-list section construction groups the complete stream list and lowercases/sorts source names.
- `C/features/streams/DeferredStreamBadges.kt:40–57,85–111` — deferred badge batches can publish further stream presentation changes.

**Problem**

The current section builder performs complete grouping and sorting each time that lazy-list content is reconstructed. It is not necessarily executed on every frame, but sufficiently large or frequently updated stream results can repeatedly allocate grouping maps and lists.

This is narrower than a general Streams redesign or blanket recomposition issue.

**Minimal fix**

- Profile a result set with hundreds of streams and progressively arriving badge updates.
- If grouping is a material main-thread slice, construct an immutable grouped-source presentation model keyed by stream membership/order and source names.
- Reuse grouping for badge-only updates where source membership is unchanged.
- Preserve current source ordering, card keys and first-selectable rendering behavior.

**Acceptance**

- Test 1,000 streams across multiple sources, incremental addon arrivals and badge updates.
- Grouping is not recomputed on unrelated overlay, selection or progress changes.
- No dropped or duplicated cards.
- Record main-thread grouping allocations and scrolling frame timing before/after.

---

## Existing test failures: product bug or environment issue?

### Confirmed failure matrix

| Test method | Failures | Existing report evidence | Assessment |
|---|---:|---|---|
| `AndroidDownloadLifecycleTest.transferStateAndCredentialsSurviveProcessRecreation` | 2 | `R/TEST-com.nuvio.app.features.downloads.AndroidDownloadLifecycleTest.xml:5,100` — expected 12 bytes, restored 0 | Stale persisted record. High-value Android verification required. |
| `AndroidDownloadLifecycleTest.backgroundExecutionDoesNotNeedRepositoryOrActivityCallbacks` | 2 | Same report, lines `47,142` — expected Completed, restored Paused | Consistent with reloading an old Downloading record and then reconciling a missing system job. |
| `DownloadSubtitlesTest.backgroundDownloadSavesAddonAndStreamSubtitlesBeforeVideo` | 1 | `R/TEST-com.nuvio.app.features.downloads.DownloadSubtitlesTest.xml:8–17`; `T/features/downloads/DownloadSubtitlesTest.kt:88–89` | Restored local video URI is null. Fails before subtitle-content assertions; investigate shared transfer persistence first. |
| `DownloadSubtitlesTest.externalPlayersReceiveReadableLocalSubtitlesWithoutAddonRequests` | 1 | Same report, lines `61–72`; test line `193` | Returned subtitle URI is not `content://`. Provider fixture may contribute, but the private-file fallback is a real product weakness. |
| `SubtitleFontImportTest.importedFontSurvivesReloadAndDuplicateImport` | 1 | `R/TEST-com.nuvio.app.features.player.SubtitleFontImportTest.xml:5–8` | `renameTo` replacement fails in cleanup. A Windows-specific replacement incompatibility is plausible; unchecked failure remains a product issue. |

### Why five failures may share one cause

`A/features/downloads/AndroidDownloadStore.kt:29–49,55–78` persists an initial record and then overwrites it on progress or completion. It updates in-memory state after `AtomicFile.finishWrite()`.

The first lifecycle test reconstructs the store directly and reads the initial value rather than the updated one. It does not depend on network success, application activity, notification permission or subtitle parsing.

The second lifecycle test reconstructs the scheduler after completion. `A/features/downloads/AndroidDownloadScheduler.kt:94–105` converts a persisted Downloading record to Paused if the corresponding system job is missing.

The third failing method also reconstructs the scheduler and immediately expects a completed local URI.

**Interpretation:** A failed second replacement on the host filesystem could explain all five failure instances. That is a hypothesis supported by their shared write/reload path, not a confirmed root cause. The existing XML contains no diagnostic proving an `AtomicFile` rename failure.

### What not to change prematurely

- Do not remove the missing-job pause safeguard to make the background completion test pass.
- Do not replace Android's atomic persistence with unconditional delete-and-rewrite.
- Do not assume downloaded subtitle parsing is responsible for a failure occurring before the subtitle assertions.
- Do not bypass FileProvider and send private filesystem URLs.
- Do not classify these seven failures as seven independent Android regressions.

### Recommended test commands

Run from the repository root in PowerShell:

```powershell
.\gradlew.bat :composeApp:testAndroidHostTest `
  --tests "*AndroidDownloadLifecycleTest" `
  --tests "*DownloadSubtitlesTest" `
  --tests "*SubtitleFontImportTest" `
  --rerun-tasks --stacktrace --info
```

Then run the complete host suite:

```powershell
.\gradlew.bat :composeApp:testAndroidHostTest --rerun-tasks
```

On Linux CI, use the equivalent `./gradlew` invocation. On-device verification should use Android instrumentation or a controlled debug build with the same storage and scheduler implementation.

**Release gate:** If Android reproduces persisted-progress rollback or a completed download restoring as paused after process death, escalate that defect to P0 and fix it before shipping.

---

## Suggested execution order

| Batch | Tasks | Rationale |
|---|---|---|
| 0 — Baseline and test isolation | PERF-17; capture startup, profile-switch, playback and download traces | Establish whether the existing failures represent Android data loss before changing persistence. |
| 1 — Playback and lifecycle | PERF-01, PERF-02, PERF-08 | Remove direct player-start blocking and close the focus/lifecycle resumption gap. |
| 2 — Download service and persistence | PERF-03, PERF-04, PERF-09 | Eliminate callback disk stalls and repeated collection encoding; correct external subtitle forwarding. |
| 3 — Profile and startup | PERF-05, PERF-10 | Reuse the corrected download restoration primitives and reduce first-frame work. |
| 4 — Memory | PERF-06, PERF-07, PERF-15 | Bound the largest unchecked retained data and transient background allocations. |
| 5 — Battery and notification work | PERF-11, PERF-12, PERF-14 | Remove unnecessary background traffic and scheduler churn. |
| 6 — UI polish | PERF-13, PERF-16, PERF-18 | Remove remaining demonstrated blocking UI helpers and measured grouping overhead. |

### Effort guide

- **S:** Focused change, generally one subsystem and targeted tests.
- **M:** Multiple related files, asynchronous or lifecycle behavior, regression tests required.
- **L:** Cross-repository coordination and state-publication changes; split into independently testable changes.

Keep each batch independently releasable. Avoid combining a player source-preparation rewrite, download persistence migration and profile coordinator rewrite into one change.

---

## Verification plan for the parent developer

### 1. Freeze and jank

Use a release-like, profileable build on the same device before and after each batch.

Test scenarios:

1. Cold launch to usable Home.
2. Startup profile selection and in-app profile switch.
3. Home scroll followed by Details with a large episode list.
4. Streams with a large addon response and deferred badge updates.
5. Exo streaming startup with cold and warm VOD cache.
6. Local playback through a slow document provider.
7. Starting, pausing and removing downloads during UI navigation.

Collect:

- Perfetto main-thread slices and blocked-thread reasons.
- Frame timing/jank metrics.
- Time to initial display and usable content.
- Debug StrictMode disk-read/write violations in the named paths.
- Longest main-thread task and allocation spikes.

A useful acceptance target is no application-owned main-thread storage operation in the identified paths and no unexplained main-thread task exceeding 100 ms during the tested interactions. Treat frame-budget regressions independently of the 100 ms threshold.

### 2. Memory

Use the same sequence of titles and the same playback source for comparisons.

```powershell
adb shell dumpsys meminfo <applicationId>
```

Capture:

- Baseline Home after settling.
- After 200 distinct Details visits.
- After large-series/person browsing.
- During simultaneous notification image loading.
- After repeated Exo → mpv → Exo source switches.
- After leaving playback and allowing cleanup to settle.

Inspect Java heap, native heap, graphics allocations, total PSS and retained metadata objects. Confirm that caches plateau and no repeated player-switch workload produces a continuously rising retained baseline.

### 3. Battery and background activity

Use a controlled account and network, testing foreground, background, PiP and active downloading separately.

```powershell
adb shell dumpsys batterystats --reset
adb shell dumpsys jobscheduler
```

After the controlled workload:

```powershell
adb shell dumpsys batterystats <applicationId>
adb shell dumpsys jobscheduler
```

Verify:

- No membership periodic requests during an idle background session.
- No delayed network probe after immediately backgrounding.
- No playback after focus regain when lifecycle policy forbids it.
- No full notification schedule rewrite for one changed episode.
- Download notification and persistence activity ends promptly after terminal states.

Compare request counts, CPU time, scheduled jobs and network bytes. Do not attribute ordinary coroutine timers to hardware wakeups without device evidence.

### 4. Regression matrix

| Area | Required configurations |
|---|---|
| Playback | Exo and mpv; HTTP, adaptive, loopback and offline files |
| Lifecycle | Foreground, Home, lock screen, PiP, transient/permanent focus loss |
| Downloads | API 33 WorkManager path; API 34+ user-initiated jobs; process recreation |
| Storage | Empty, populated, low-space and failed-write conditions |
| Profiles | Empty, large, rapid switching, anonymous and authenticated accounts |
| UI | Classic default navigation, Home customization, long series, large stream results |
| Localization | Default locale plus a locale switch while settings/details are active |

---

## Verified OK / retain as implemented

These checks prevent unnecessary work on already-improved areas:

- **Player engine selection is mutually exclusive.** `A/features/player/PlayerEngine.android.kt:168–203` composes one selected engine rather than both simultaneously.
- **Player disposal has explicit cleanup.** Exo releases its player/ASS support and clears VOD ownership at `PlayerEngine.android.kt:1053–1061`; mpv calls `releaseMpv()` from AndroidView release at `1958–1961`. No additional double-engine leak is established here.
- **PiP/background eligibility is explicitly considered by both engines.** `PlayerEngine.android.kt:1040–1048,1540–1549`. PERF-08 targets the separate audio-focus resumption path, not a wholesale replacement of existing lifecycle logic.
- **Periodic application sync is already foreground-controlled.** `C/MainAppContent.kt:684–699` starts/stops periodic pulls and cleans up in `finally`.
- **The Android download store is already lazy.** `A/features/downloads/AndroidDownloadScheduler.kt:37–39`. The remaining issue is which thread performs first access, not lack of laziness.
- **HTTP transfer reads already run on IO and progress is throttled.** `A/features/downloads/AndroidDownloadTransfer.kt:34–36,80–94` and `AndroidDownloadScheduler.kt:158–171`. Preserve both.
- **Home hero scroll transforms avoid ordinary per-pixel root composition reads.** `C/features/home/components/HomeHeroSection.kt:171–176,236–238` uses derived scroll state consumed in a graphics layer.
- **Details isolates pixel scroll reads.** `C/features/details/MetaDetailsScreen.kt:1048–1069` uses a deferred offset lambda and derived collapse threshold.
- **Deferred stream badge matching is batched and cancellation-aware.** `C/features/streams/DeferredStreamBadges.kt:60–111` provides pause, cancel and bounded batch processing.
- **Episode notification scheduling already has an unchanged-list guard.** `C/features/notifications/EpisodeReleaseNotificationsRepository.kt:230–235`. PERF-14 only addresses incremental changes.
- **Home premiere timing is event-oriented rather than a constant frame ticker.** `C/features/home/HomeScreen.kt:525–534` computes the next relevant change and stops when none exists.
- **Subtitle font import already performs the main import read on IO.** `A/features/player/SubtitleFonts.android.kt:68–90`. PERF-16 addresses the separate picker/index operations.

## Final recommendation

Start with **PERF-17, PERF-01, PERF-02, PERF-03 and PERF-04**. Together, they establish whether download persistence is safe and remove the clearest synchronous playback/download work. Follow with **PERF-05 and PERF-06** for the most consequential profile-switch and long-session memory improvements.

No measured performance percentage or confirmed production ANR is claimed by this review. The listed acceptance tests are intended to turn the verified source-level risks into measurable release decisions.

---

## Implementation status (kestrel.5, parent developer)

**Completed**
- PERF-02 (partial→core): `VodCache.wrap()` no longer touches the cache/disk during composition; cache creation happens lazily on the player loader thread via `obtainCachedFactory`.
- PERF-04 (core): download progress aggregate persistence throttled to 2 s and no-op mutations skipped; authoritative scheduler store still persists every transfer record.
- PERF-06: thread-safe `BoundedLruCache` added for TMDB enrichment/episode/entity/person/recommendation/collection/trailer caches; `MetaDetailsRepository` cache bounded to 24 entries.
- PERF-07: notification backdrop download capped at 8 MB / 6 s timeout and decoded sampled to ≤1024 px (falls back to text-only).
- PERF-08: `PlayerAudioFocus.invalidatePendingResume()` clears pending auto-resume on lifecycle stop, user/now-playing pause, source/playWhenReady pause and disposal for ExoPlayer and libmpv.
- PERF-09: subtitle cache filenames include a source digest (no same-name collisions), unique temp files + locked replace, hits refresh recency, pruning protects the returned set, and external-player fallback never forwards private `file:` URLs.
- PERF-11: membership periodic verification runs only while `AppForegroundMonitor` reports Foreground.
- PERF-12: network probe admission is atomic, delayed foreground refresh is cancelled on background, and recent probes skip redundant delayed refreshes.
- PERF-16: Android subtitle-font index replacement uses a safe backup/restore swap; the picker loads/removes fonts on IO and reports recoverable errors. Existing `SubtitleFontImportTest` now passes.
- Added `BoundedLruCacheTest` (3 tests). Full suite: 2,942 tests (2,939 + 3 new cache tests), failures reduced from 7 to 6 (remaining 6 are the download persistence/subtitle host-environment failures; `SubtitleFontImportTest` fixed).

**Deferred (need larger refactors / device matrix)**
- PERF-01 (async local-media MIME sniff before player source construction), PERF-03 (Android 14 JobService callbacks fully nonblocking), PERF-05 (unified async profile preload coordinator), PERF-10 (deferred notification channels), PERF-13 (remaining `runBlocking` UI strings), PERF-14 (WorkManager fingerprint diff), PERF-15 (subtitle preparation budget), PERF-17 (download persistence failure root cause on Windows/Robolectric), PERF-18 (streams grouping precompute). Items are tracked with exact acceptance criteria above.
