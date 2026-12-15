# AUDIT — Nuvio Mobile → fork Kestrel

Data audit: 2026-12-15
Commit analizzato: `6ae08514` (branch upstream `cmp-rewrite`)
Ambiente: Windows 11, 32 GB RAM, NVIDIA RTX 5060; JDK 21; Gradle 9.4.1; AGP 9.2.0; Kotlin 2.4.10.
Dispositivo di misura: Android Emulator API 36 (`google_apis`, x86_64), 1080×2400 @ 420 dpi, 6 GB RAM, 4 core, GPU host.

Documenti di dettaglio (evidenza file:riga per ogni finding):
- [`Docs/audit/compose-startup-audit.md`](Docs/audit/compose-startup-audit.md)
- [`Docs/audit/player-network-audit.md`](Docs/audit/player-network-audit.md)
- [`Docs/audit/build-deps-audit.md`](Docs/audit/build-deps-audit.md)

---

## 1. Architettura e funzionalità

- **Kotlin Multiplatform + Compose Multiplatform** con UI condivisa in `composeApp/src/commonMain` e implementazioni `expect/actual` Android (`androidMain`, `androidFull`, `androidPlaystore`) e iOS (`iosMain`, `iosFull`, `iosAppStore`). `iosApp` è il wrapper SwiftUI/Xcode.
- **Dimensioni**: ~1.708 file Kotlin, ~414 file di test. Moduli Gradle: `:composeApp`, `:androidApp`, `:baselineprofile`.
- **Flavor**: `full` (tutte le funzionalità: plugin QuickJS, Usenet, P2P, aggiornamenti in-app) e `playstore` (rimuove servizi foreground, updater e plugin). Build type: `debug`, `release`, `benchmark`.
- **Dominio**: catalogs/addon Stremio, libreria, watched/watch-progress, Trakt/Simkl/MDBList/TMDB/IMDb, debrid (Real-Debrid, TorBox, Premiumize), server media (Plex, Jellyfin, Emby, Silo, MediaBrowser), player ExoPlayer+Media3 e libmpv, sottotitoli ASS (libass), Audio Sync (sherpa-onnx/ONNX Runtime), Usenet (`libnuvio_usenet`, Go), P2P/streaming (`libnuvio_engine`), download, Watch Party, notifiche/episodi, profili multipli, sync Supabase, Sentry.
- **Librerie native**: 21 `.so` per ABI (mpv, FFmpeg, libass, ONNX Runtime, sherpa-onnx, nuvio_engine, nuvio_usenet, QuickJS, gav1, mpegh, sentry…). AAR locali in `composeApp/libs`.
- **Dipendenze principali**: Compose MP 1.13.0, Material3 1.13.0, Kotlin 2.4.10, Coil 3.6.3, Ktor 3.4.1, Media3 1.8.0 (AAR locali + moduli Maven), mpv-android-lib 0.2.2, Supabase-kt 3.4.1, Sentry 8.47.0, WorkManager 2.10.3, Haze 1.7.3, reorderable 3.0.0, Compottie 2.3.3.
- **SDK**: minSdk 24, targetSdk 36, compileSdk 37.1 (AGP 9.2.0 avvisa: testato fino a 37.0).

## 2. Baseline misurata (prima delle modifiche)

| Metrica | Valore |
|---|---|
| APK debug universale `fullDebug` | **253,51 MB** (4 ABI, 25 dex, 45,98 MB dex compressi) |
| APK release `fullRelease` arm64-v8a | **69,43 MB** |
| APK release `fullRelease` armeabi-v7a | **66,55 MB** |
| APK release `fullRelease` x86 | **72,50 MB** |
| APK release `fullRelease` x86_64 | **72,53 MB** |
| Cold start release x86_64 (primo avvio dopo install) | 606 ms |
| Cold start release x86_64 (3 run successive) | 330 / 340 / 330 ms → **mediana 330 ms** |
| Cold start debug x86_64 | ~3,40 s (3.513 / 3.393 / 3.449 ms) |
| Warm start debug | 57–76 ms |
| PSS release — schermata auth | **87,1 MB** (`dumpsys meminfo`) |
| PSS release — Home (profilo locale, nessuna sorgente) | **69,9 MB** (Java heap 20 MB, Native heap 18 MB) |
| PSS debug — Home | 203,1 MB |
| CPU idle (Home, 5 s) | 0,0 % |
| Test `:composeApp:testAndroidHostTest` | **2.938 test, 7 failure pre-esistenti, 14 skipped** (393 suite) |

Failure pre-esistenti (da non attribuire alle ottimizzazioni):
`AndroidDownloadLifecycleTest` (3: `transferStateAndCredentialsSurviveProcessRecreation`, variante `[34]`, `backgroundExecutionDoesNotNeedRepositoryOrActivityCallbacks`, variante `[34]`),
`DownloadSubtitlesTest` (2: `backgroundDownloadSavesAddonAndStreamSubtitlesBeforeVideo`, `externalPlayersReceiveReadableLocalSubtitlesWithoutAddonRequests`),
`SubtitleFontImportTest` (1: `importedFontSurvivesReloadAndDuplicateImport`).

> Nota: il backend Supabase non è configurato nel repository (nessun segreto committato). La baseline UI/network è quindi con profilo locale e backend vuoto (`https://localhost`), che è anche il default previsto per il fork indipendente. L'emulatore non è un dispositivo reale: i valori sono comparativi A/B, non assoluti. La misura energetica precisa richiede un dispositivo fisico con batterystats/Perfetto; sull'emulatore si misurano CPU time e frame persi come proxy.

### Composizione APK release arm64 (69,2 MB compressi)

| Categoria | Compresso | Note |
|---|---:|---|
| Librerie native (21 `.so`) | ~41 MB | onnxruntime 7,96; avcodec 6,31; mpv 6,10; nuvio_usenet 4,51; nuvio_engine 4,45; c++_shared 2,42; ffmpegJNI 2,22; sherpa 1,97; avfilter 1,85; avformat 1,62; libass 1,30; gav1 0,74; swscale 0,56; quickjs 0,43; avutil 0,33; mpegh 0,33; sentry 0,27; altri |
| Dex (R8) | 11,21 MB | 4 dex; `classes3.dex` 5,15 MB |
| `assets/composeResources` | 9,66 MB | 350 file: stringhe localizzate in `.cvr` (~31 locale), font, drawable |
| `assets/subfont.ttf` | 2,89 MB | font sottotitoli di default |
| Altri assets | 3,10 MB | licenze, shader, modelli VAD ecc. |
| `res/` + `resources.arsc` | 1,66 MB | 754 file in `res/` |
| `META-INF` | 0,05 MB | |

## 3. Findings e priorità

Legenda: **P0** startup bloccato/ANR/OOM; **P1** jank o costo sostenuto su hot path; **P2** spreco misurabile; **P3** pulizia/opportunità.

### P0 — Startup e main thread

| ID | Finding | Evidenza | Soluzione |
|---|---|---|---|
| P0-1 | Caricamenti sincroni SharedPreferences + decode JSON dentro `remember { Repo.ensureLoaded() }` durante la composizione del root | `MainAppContent.kt:251-261, 308-317, 332-357, 405-408, 715-718`; `WatchedRepository.kt:168-263`; `WatchProgressRepository.kt:308-406`; `LibraryRepository.kt:119-165`; `AddonRepository.kt:72-103`; `HomeCatalogSettingsRepository.snapshot()` | Spostare i load su `Dispatchers.Default`/`IO` in scope repository, pubblicare stato; rimuovere `ensureLoaded()` dalla composizione; inizializzare i repository in modo lazy/asincrono. |
| P0-2 | `ProfileRepository.selectProfile()` esegue ~35 `onProfileChanged()` sincroni sul main (decode/encode JSON, prefs, `setApplicationLocales`) | `ProfileRepository.kt:176-217`; `AppGate.kt:349-395`; audit compose §P0-2 | Rendere il cambio profilo asincrono (`suspend`/scope Default), pubblicare su Main solo lo stato finale; riusare i payload precaricati. |
| P0-3 | `MainActivity.onCreate` fa 62+ inizializzazioni sincrone: 63 `getSharedPreferences`, 7 binder IPC per l'icona, `SentryAndroid.init`, stats file ASR, `AndroidDownloadStore.load()` (scan directory + JSON di tutti i download), 2 canali notifica con `runBlocking { getString }`, `AppCompatDelegate.setApplicationLocales` **prima** di `super.onCreate` | `MainActivity.kt:84-172`; `ThemeSettingsStorage.android.kt:36-39`; `AppIconPlatform.android.kt:29-89`; `SentryInitializer.kt:28-87`; `AndroidDownloadStore.kt:22-26, 71-82`; `DownloadsLiveStatusPlatform.android.kt:254-271` | Storage `getSharedPreferences` lazy; spostare `AppIconPlatform`, Sentry, download store e canali su IO/background o lazy; applicare la lingua una sola volta dopo `super.onCreate`. |
| P0-4 | `AppEnvironment` e `HomeScreen` decodificano di nuovo preferenze JSON in composizione (`ThemeSettingsRepository`, `HomeCatalogSettingsRepository`, `ContinueWatchingEnrichmentCache`, `TrackingSettingsRepository`) | `App.kt:96-104`; `HomeScreen.kt:139-181, 362-379` | Caricamento asincrono una tantum; valore iniziale economico + aggiornamento da StateFlow. |

### P1 — Compose, player, stato

| ID | Finding | Evidenza | Soluzione |
|---|---|---|---|
| P1-1 | Player: l'intero sottoalbero UI legge `playbackSnapshot` (aggiornato ogni 250 ms) → ricomposizione completa 4 volte/s durante la riproduzione | `PlayerScreenRuntimeUi.kt:58, 110, 128, 136`; `PlayerEngine.android.kt:651-655, 1390-1396` | Non leggere lo snapshot nel root; passare lambda `positionMs()`/stati derivati grossolani; leggere solo nelle foglie (timeline/tempo). |
| P1-2 | Player: `LaunchedEffect` chiave su `positionMs` grezzo → cancella/riavvia 4 coroutine/s per tutta la durata | `PlayerScreenRuntimeEffects.kt:710-745` | Usare `positionSeconds` derivato (già calcolato altrove) invece di `positionMs`; evitare riavvii se il valore non cambia. |
| P1-3 | HomeScreen monolitica: ~15 `StateFlow` raccolti in cima, proiezioni pesanti in `remember` sul main (next-up, continue watching, badge watched), qualsiasi emissione ricompone tutto il root | `HomeScreen.kt:139-183, 213-583, 921-985` | Estrarre sezioni con collect mirati, spostare le proiezioni pesanti su `Dispatchers.Default` in `produceState`/repository, pubblicare un `HomeProjection` immutabile. |
| P1-4 | Due `collectAsState()` (non lifecycle-aware) per **ogni** card poster (stile card + profondità) + `ensureLoaded()` per card | `CardDepthEffect.kt:17-31`; `PosterCardStyleCompose.kt:5-11`; `ShelfComponents.kt:138, 158`; ~30–70 collector visibili | Fornire i due stati una volta con `CompositionLocal` (o hoist al root) e usare `collectAsStateWithLifecycle`. |
| P1-5 | `NuvioShelfSection` ricalcola `withDuplicateSafeLazyKeys` a ogni ricomposizione; lambda di click create per item impediscono lo skipping | `ShelfComponents.kt:93-108`; `HomeCatalogSection.kt:80-92`; `HomePosterCard.kt:24-49` | `remember(entries, key)` sulle chiavi; callback stabili passando item+callback o `remember(onPosterClick)`; precalcolare data/membership. |
| P1-6 | `RootTabHost` tiene in composizione per sempre tutti i tab visitati (memoria + effetti/collect non fermati) | `RootTabHost.kt:40-106` | Comporre solo il tab attivo usando `SaveableStateProvider` per preservare lo stato, oppure al massimo un tab precedente. |
| P1-7 | Timer Home non legati alla visibilità: clock premiere `while(true)`, hero auto-scroll ogni 8 s | `HomeScreen.kt:513-521`; `HomeHeroSection.kt:139-146` | `ScreenActivityEffect`/lifecycle per il clock; hero auto-scroll solo se schermo attivo e non in interazione, stop in risparmio energetico. |
| P1-8 | Hero: fino a 3 banner full-screen decodificati + analisi saliency/Dijkstra su 3 immagini all'avvio/page change | `HomeHeroSection.kt:226-260, 300-330`; `BackdropFocus.kt:446-512` | Analizzare solo la pagina corrente, dopo il primo frame; dimensionare le immagini; cache LRU limitata. |
| P1-9 | Locale/tema applicati 2–3 volte per avvio (pre-super.onCreate, in composizione, a ogni profile change) | `ThemeSettingsStorage.android.kt:36-39, 100-123`; `ThemeSettingsRepository.kt:75-92`; `App.kt:96-104` | Applicare solo se diverso dall'attuale e una sola volta; rimuovere da composizione e da `initialize`. |
| P1-10 | Letture `runBlocking { getString(...) }` in ~40 punti del codice comune/android, inclusi listener player e notifiche download | `PlayerEngine.android.kt:786, 2759-2760, 3268`; `DownloadsLiveStatusPlatform.android.kt:137-206`; `ProfileRepository.kt:79`; `MetaDetailsParser.kt`; `TmdbMetadataService.kt` | Pre-risolvere le stringhe in composizione o rendere le funzioni `suspend`; per Android usare `context.getString`. |
| P1-11 | `Theme.kt` ricrea color scheme, tokens e typography a ogni ricomposizione di `NuvioTheme` | `Theme.kt:203-223` | `remember(appTheme, customThemeColors, amoled)` per lo scheme/token; typography/tokens costanti. |

### P1/P2 — Player e media

| ID | Finding | Evidenza | Soluzione |
|---|---|---|---|
| PL-1 | libmpv: snapshot storm event-driven (`time-pos`/`buffering`) + ticker 250 ms; ogni evento lancia coroutine Main e legge ~15 proprietà sul thread mpv; comandi accodati dietro gli snapshot | `PlayerEngine.android.kt:1558-1568, 1597-1602, 1808-1816, 2283-2350`; `MpvSurfaceView.android.kt:51-55` | Coalescere gli eventi (`Channel.CONFLATED`/throttle) o rimuovere il percorso event-driven e usare un solo ticker; leggere solo i campi necessari. |
| PL-2 | Ticker ExoPlayer 250 ms sempre attivo anche in pausa/background | `PlayerEngine.android.kt:1390-1396` | Tick solo se `isPlaying`/`BUFFERING`; dispatch sugli eventi di stato. |
| PL-3 | LoadControl ExoPlayer: default 50 s min/max senza byte cap; modalità custom consente target 100 MB su heap Java | `NuvioExoPlayerPerformanceHelper.kt:88-104, 157-207`; `PlaybackBufferSettings.kt:13-18`; `PlatformExoPlayback.android.kt:23-35` | Usare default app 15 s/45 s, `.setTargetBufferBytes(...)` 48–64 MB, scalare il target heap in base a `maxHeap`. |
| PL-4 | `VodCache.wrap()` crea `SimpleCache`/DB e scansiona la directory sul thread di composizione alla prima riproduzione | `PlayerEngine.android.kt:411-432`; `VodCache.kt:119-175` | Inizializzazione asincrona su IO (`CompletableDeferred`/factory lazy). |
| PL-5 | Now-playing artwork: download raw con `HttpURLConnection` (bypassa Coil) + 4 copie bitmap full-size (≈16 MB per sessione) | `PlayerNowPlayingController.android.kt:300-322, 463-497` | Usare Coil con size richiesta; una sola bitmap condivisa per album/display/notification; riciclare le vecchie. |
| PL-6 | Cache sottotitoli svuotata interamente e riscaricata in sequenza a ogni apertura player esterno; nessun cap/timeout | `SubtitleFileCache.kt:52-106` | Cache riutilizzabile per URL/hash, download parallelo limitato (Semaphore 4), timeout espliciti, cap dimensione. |
| PL-7 | libmpv `demuxer-max-bytes` e `demuxer-max-back-bytes` = 64 MB ciascuno → fino a ~128 MB per stream | `PlayerEngine.android.kt:2064-2065, 2811-2812` | Back cache 16–24 MB; forward 32–64 MB adattivo; `vd-lavc-film-grain=auto` invece di `cpu` (`:2068`). |
| PL-8 | Sottotitoli/ASS in modalità `VIDEO_EFFECT` ricreano ExoPlayer a metà playback (doppio prepare) | `PlayerEngine.android.kt:461-479, 970-1003` | Attivare l'effetto prima del prepare o allegarlo al player esistente. |
| PL-9 | Notifiche episodi: backdrop scaricato e decodificato a piena risoluzione senza sampling/cap | `EpisodeReleaseNotificationPlatform.android.kt:228-233` | `inSampleSize`/Coil size, cap bytes. |

### P2/P3 — Rete, cache, Coil, background

| ID | Finding | Evidenza | Soluzione |
|---|---|---|---|
| N-1 | Nessuna cache in memoria per catalogs: `HomeRepository.refresh` rifetcha tutte le sezioni anche con `cachedSections`; `CatalogRepository` non ha page cache; dedupe solo in-flight; OkHttp cache utile solo se l'addon invia header Cache-Control | `HomeRepository.kt:50-163, 195-262`; `CatalogRepository.kt:36-54, 126-165`; `CatalogData.kt:32-70`; `AddonPlatform.android.kt:89-137` | Cache TTL in memoria (es. 120 s, LRU bounded, bypass `forceRefresh`) in `CatalogData`/`CatalogRepository`; riuso sezioni Home quando `force=false` con revalidation in background. |
| N-2 | Manifest addon: refresh di tutti in parallelo all'avvio/refreshAll con `Cache-Control: no-cache` | `AddonRepository.kt:74-96, 317-328`; `AddonHttpClient.kt:3-14` | `Semaphore(3-4)`, richieste condizionali (ETag/If-None-Match) invece di forzare no-cache. |
| N-3 | Coil: `crossfade(true)` globale su tutte le immagini (griglie poster incluse), cache memory/disk non dimensionate, client Ktor Coil senza timeout | `NuvioApplication.kt:29-58`; `App.kt:73-96` | Crossfade off globale (on solo su hero/detail), `memoryCache { maxSizePercent(0.15) }`, `diskCache { maxSizeBytes(...) }`, `HttpTimeout` sul client Coil. |
| N-4 | Hero richiede immagini full-screen senza size; rotate ogni 8 s decodifica nuovo banner | `HomeHeroSection.kt:85, 140-260` | `ImageRequest.size(...)` coerente al layout; preload solo pagina successiva. |
| N-5 | `Modifier.blur(18.dp)` sulle card continue-watching (opt-in) → layer offscreen per card in scroll | `HomeContinueWatchingSection.kt:745, 1080, 1196` | Blur su bitmap downscalata o solo API 31+; fallback scrim su API <31. |
| N-6 | Scope coroutine app-lifetime mai cancellati; fetch dedupe in `CatalogData.inflightRequestScope` sopravvive alla cancellazione del chiamante | `HomeRepository.kt:38`; `CatalogRepository.kt:28`; `CatalogData.kt:34`; `VodCache.kt:41`; ecc. | Accettabile per singleton app; per `CatalogData` valutare cancellazione quando tutti i waiter spariscono. |
| N-7 | `NetworkStatusRepository` esegue probe HTTPS multipli all'avvio (gstatic/cloudflare + Supabase) | `NetworkStatusRepository.kt:60-160`; `AppGate.kt:118-124`; `MainAppContent.kt:548-554` | Eseguire dopo il primo frame; un solo probe pubblico se backend non configurato; evitare di bloccare il gate. |
| N-8 | Delay artificiali: 5 s fallback `initialHomeReady`, 1,2 s overlay profile switch | `MainAppContent.kt:548-554, 2121-2125` | Segnali reali di readiness + timeout cancellabile. |
| N-9 | `AndroidDownloadStore.load()` eager nel costruttore | `AndroidDownloadStore.kt:22-26, 71-82` | Load lazy su IO al primo accesso. |
| N-10 | `Theme.kt`/nav bar: allocazioni per ricomposizione, `chunked(columns)` non memorizzato in Library | `LibrarySavedContent.kt:192-210`; `MainTabsDestination.kt:102-130`; `Theme.kt:203-223` | `remember` su chunk e items; estrarre item stabili. |

### Build, dipendenze, APK, native, R8, baseline profile

| ID | Finding | Evidenza | Soluzione |
|---|---|---|---|
| B-1 | Release include `ndk { debugSymbolLevel = "FULL" }`: simboli nativi di debug nel pacchetto di distribuzione | `androidApp/build.gradle.kts` buildTypes.release | Rimuovere per release (o `SYMBOL_LEVEL` separato per upload Sentry); misurare riduzione APK. |
| B-2 | Regole R8 molto ampie: `-keep class androidx.media3.** { *; }`, `io.ktor.**`, `io.github.jan.supabase.**`, `is.xyz.mpv.**`, `com.dokar.quickjs.**`, plugin/p2p/engine, intere `StreamsScreenKt`/`PlayerScreenKt` | `composeApp/proguard-rules.pro` | Restringere le keep rule a classi/metodi realmente riflessivi; abilitare `proguard-android-optimize.txt` già attivo + test runtime player/addon/plugin; misurare dex e performance. |
| B-3 | `keepDebugSymbols += "**/libnuvio_usenet.so"` + `useLegacyPackaging = true` estraggono **tutte** le librerie native su disco (~>100 MB), aumentando install size/tempo; `libnuvio_usenet.so` è eseguibile e deve restare intatto per checksum | `androidApp/build.gradle.kts` packaging | Mantenere `useLegacyPackaging` solo se necessario all'eseguibile Usenet; documentare e valutare split/feature module per Usenet. Non toccare il checksum senza aggiornare `prebuilt/manifest.json`. |
| B-4 | Baseline profile: file generati enormi (128.423 righe totali: `baseline-prof.txt` 11.375 + generated `baseline-prof` 62.630 + `startup-prof` 54.418; 15.433 righe `com/nuvio/app`, 23.360 `androidx`), committati il 13/11 su HEAD del 15/12; generatore copre solo Home/Details/tabs con `Thread.sleep(6s)`, target hard-coded `com.nuviodebug.com`, `runJourney` ingoia i fallimenti, `automaticGenerationDuringBuild=false` | `baselineprofile/...`; `androidApp/src/main/generated/baselineProfiles/*`; `androidApp/src/main/baseline-prof.txt` | Rigenerare con journey completi (gate/profilo, cataloghi, search, library, settings, player), far fallire il generatore su journey falliti, usare `wait` invece di sleep, coprire gate e startup; verificare dimensione/qualità del profilo. |
| B-5 | Dipendenze esplicite non usate o ridondanti: `gson:2.11.0` (0 import), `guava:33.3.1-android` (0 import), `androidx.recyclerview:1.4.0` (0 import), `okhttp:4.12.0` esplicito (risolto a 5.3.2 da Ktor/Coil) | `composeApp/build.gradle.kts:500-540` | Rimuovere/alignare dopo verifica `dependencyInsight` e test; tenere `re2j` (usato da Usenet). |
| B-6 | `largeHeap="true"` sempre attivo; heap Java/Dalvik disponibile aumentato, utile solo se il buffer Exo su heap e le bitmap Coil lo richiedono | `androidApp/src/main/AndroidManifest.xml`; `PlaybackBufferSettings.kt`; `PlatformExoPlayback.android.kt` | Dopo il cap byte del buffer Exo e la riduzione bitmap, testare A/B con e senza `largeHeap` su playback reale; rimuovere se non necessario o documentare il motivo. |
| B-7 | `usesCleartextTraffic="true"` e `network_security_config` con cleartext permesso globalmente (necessario per addon/server HTTP arbitrari) | `AndroidManifest.xml`; `res/xml/network_security_config.xml` | Mantenere per compatibilità addon, ma restringere se possibile; non è un problema di performance. |
| B-8 | Avviso AGP: compileSdk 37.1 > massimo testato 37.0 | `gradle/libs.versions.toml` | Allineare a 37.0 o aggiornare AGP/suppress motivato; non impatta runtime ma la riproducibilità. |
| B-9 | `gradle.properties` con heap molto alti (12 GB Gradle, 8 GB Kotlin daemon, 16 GB native) | `gradle.properties` | Ok su questa macchina (32 GB); per CI/contributor ridurre con default più bassi o documentare requisiti. |
| B-10 | iOS: `PRODUCT_BUNDLE_IDENTIFIER` multipli `com.nuvio.*`, URL scheme `nuvio`, display name Nuvio, asset icon set originali; build piena `full` richiede XCFramework locali (`../nuvio-engine`, `../nuvio-usenet-engine`) non inclusi | `iosApp/Configuration/Config.xcconfig`; `iosApp/iosApp.xcodeproj/project.pbxproj`; `iosApp/iosApp/Info.plist`; `composeApp/build.gradle.kts:185-275` | Rebrand di bundle id/scheme/display name/asset; documentare prerequisiti build iOS full (`NUVIO_IOS_DISTRIBUTION=appstore` per build senza framework locali). |
| B-11 | Asset pesanti: `subfont.ttf` 2,89 MB, risorse Compose 9,66 MB (stringhe 31 locale `.cvr` + drawable), `libonnxruntime` 22 MB raw | APK release | Opportunità: font sottotitoli on-demand/rimozione se non usato, snapshot locale strings solo per locale richieste (già separate per config?), modello ASR on-demand. Non rimuovere funzionalità senza scelta esplicita. |
| B-12 | Payload nativo per ABI molto pesante: arm64 104,2 MiB, armv7 85,4 MiB, x86 112,1 MiB, x86_64 116,8 MiB (418,6 MiB con 4 ABI); `libonnxruntime.so` 22,25 MB raw (Audio Sync) è il singolo file più grande | `androidApp/build/intermediates/merged_native_libs/...`; AAR in `composeApp/libs` | Budget di size per ABI in CI; escludere `x86` dalle release; valutare feature module/on-demand per sherpa-onnx (Audio Sync); `subfont.ttf` 6,35 MB non compresso nell'AAR mpv. |
| B-13 | Release include anche ABI `x86` (emulatori vecchi) oltre a arm64/armv7/x86_64; splits solo su `assemble*Release`, debug/benchmark universali | `androidApp/build.gradle.kts` splits.abi | Rimuovere `x86` dalle release pubbliche (Play richiede arm64/armv7; x86_64 per emulatori); mantenere split per ABI. |
| B-14 | `material-icons-extended` trascina un AAR da 35 MB per 144 icone distinte; `annotation-experimental:1.3.1` è un pin stantio risolto a 1.4.1; mix Ktor 3.4.0/3.4.1; `kotlin-reflect` 2.3.10 con Kotlin 2.4.10 | `gradle/libs.versions.toml`; dependency resolution | Valutare set di icone ridotto o dipendenza da singole icone; allineare versioni; R8 può rimuovere icone non usate se non vengono applicate keep rule larghe. |
| B-15 | Sicurezza/config: cleartext HTTP permesso globalmente su Android (`usesCleartextTraffic=true` + NSC base-config) e ATS disabilitato globalmente su iOS; manca privacy manifest iOS ed export-compliance key; release iOS firmata con identità di sviluppo/preview abilitate | manifest, `network_security_config.xml`, `iosApp/iosApp/Info.plist`, pbxproj | Documentare la necessità per addon/media server HTTP arbitrari; valutare opt-in esplicito per host HTTP; aggiungere privacy manifest/export compliance e hardening release iOS. |
| B-16 | Baseline profile duplicati: `baseline-prof.txt` legacy 1,4 MB + generated 6,9 MB + startup 5,7 MB (12,6 MB, ~117k righe); startup profile 97% sovrapposto al baseline; solo 2.596 regole app | `androidApp/src/main/baseline-prof.txt`; `androidApp/src/main/generated/baselineProfiles/*` | Rimuovere il profilo legacy se non più necessario, rigenerare un profilo unico e misurato; verificare dimensione effect su startup/dexopt. |

## 4. Aree verificate OK (da non "ottimizzare" per errore)

- ExoPlayer: listener/analytics rimossi, player rilasciato in `DisposableEffect`, audio focus abbandonato, now-playing controller rilasciato (`PlayerEngine.android.kt:1010-1056, 665-678`).
- libmpv: `releaseMpv()` chiude player e dispatcher; `released` guardia su tutti i path (`MpvSurfaceView.android.kt:88-97`).
- Ricerca/lista: chiavi Lazy già presenti con gestione duplicati; `Shimmer` condivide un'unica animazione e si ferma senza consumer.
- `MainAppContent` usa già `collectMappedAsState`/`distinctUntilChanged` per vari flussi; `collectAsStateWithLifecycle` usato in 249 punti.
- Cache HTTP addon 50 MB configurata in `MainActivity.onCreate` prima della UI; dedup in-flight catalogs funzionante.
- Download/WorkManager: vincoli di rete, progress throttled a 1 s, job cancellabili.

## 5. Piano di intervento (milestone)

1. **M1 — Audit** (questo documento + baseline riproducibile).
2. **M2 — Rebranding Kestrel**: nome centralizzato (`brand.properties` → `BrandConfig` generato), `applicationId`/bundle id `app.kestrel.mobile`, scheme `kestrel`, icone/logo/splash corallo+carbone, rimozione servizi Nuvio di default (backend/auth/updater/link), attribuzioni GPL preservate.
3. **M3 — Performance player/UI**: fix P1-1/P1-2 (ricomposizione 4 Hz), PL-1/PL-2 (ticker/snapshot), PL-3 (buffer Exo), PL-5 (artwork), PL-7 (cache mpv), P1-4 (collect per card), P1-11 (remember tema).
4. **M4 — Rete/cache/Coil/startup**: cache TTL catalogs, Coil config, hero sizing, download store lazy, locale once, `runBlocking` ridotti; B-1/B-5 (debug symbols, deps inutili), eventuale `largeHeap`.
5. **M5 — Test e benchmark**: test unitari, benchmark prima/dopo su emulatore (startup, PSS, CPU, janky frames, APK size), verifica E2E con addon locale + video di test (playback, tracce audio, sottotitoli, addon, navigazione, auth locale), aggiornamento `Docs/audit/` con risultati reali.

Ogni milestone avrà commit separato sul branch `kestrel`.

## 6. Risultati post-ottimizzazione (2026-12-15)

Dettaglio completo in [`Docs/audit/BENCHMARKS.md`](Docs/audit/BENCHMARKS.md). Sintesi:

- **Rebranding Kestrel (Android-only)**: `brand.properties` → `BrandConfig` generato, `applicationId` `app.kestrel.mobile` (debug `.debug`, benchmark `.benchmark`), deep link `kestrel://`, icone/wordmark/splash corallo+carbone, testi utente in 31 locale, onboarding locale senza backend, updater/community/servizi Nuvio disattivati di default, attribuzione GPL/Nuvio Mobile mantenuta. `iosApp/` non modificato (fuori scope).
- **Player**: eliminata la lettura dello snapshot 250 ms dal root UI del player; effetto skip keyed sul secondo derivato; ticker Exo/mpv solo quando attivo; rimossi snapshot su `time-pos`; buffer Exo 15/45 s + cap 64 MB, cache mpv 48+16 MB; artwork now-playing condiviso; subtitle cache riusabile/parallela/limitata.
- **Rete/cache/Coil/startup**: cache TTL 120 s dei cataloghi, refresh manifest limitato a 3 concorrenti, Coil senza crossfade globale con cache 15%/128 MB e timeout, stato card hoistato via CompositionLocal, locale applicato una sola volta, download store lazy.
- **Build**: rimossi simboli nativi di debug dalla release, rimossa ABI `x86` dalle release (4→3 APK, −73,4 MB di artefatti totali), rimosso Gson, `largeHeap` rimosso e verificato con playback reale. Guava e RecyclerView sono stati mantenuti perché richiesti a runtime dagli AAR Media3 locali / `PlayerView` (verificato con test E2E: la loro rimozione causava `NoClassDefFoundError`).
- **Risultati misurati**: APK release arm64 69,43 → **69,13 MB**; debug 253,51 → **253,15 MB**; PSS Home (post-GC) 81,3 → **78,2 MB**; cold start ~630 → ~563 ms (emulatore rumoroso, indicativo); richieste catalogo duplicate durante il flow 1 → **0**; test 2.938 con gli stessi 7 fallimenti pre-esistenti e nessuna nuova regressione.
- **Verifica E2E**: addon Stremio locale, catalogo 60 film, dettagli, stream MP4 30 s, 2 tracce audio (selezione Italiano verificata), 2 sottotitoli embedded (Italiano selezionato e renderizzato), sottotitoli addon visibili, navigazione tab/player.
- **Non eseguito / rimandato**: rigenerazione completa dei baseline profile e restringimento delle keep rule R8 larghe (rischio riflessione/JNI/DRM: serve matrice device più ampia); misura energetica reale e macrobenchmark su dispositivo fisico; ottimizzazione avvio dei 62 `initialize` dei repository e `VodCache` async (tracciati sopra).
