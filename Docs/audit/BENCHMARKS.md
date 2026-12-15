# Kestrel — Benchmark e verifica (before/after)

Data: 2026-12-15. Branch `kestrel` (base `6ae08514`).
Tutte le misure sono state eseguite sullo stesso emulatore Android API 36 (`google_apis`, x86_64),
1080×2400 @ 420 dpi, 6 GB RAM, 4 core, GPU host; dispositivo rooted solo per injectare il profilo/addon di test.

## Fixture di test

- `Docs/audit/fixture/server.py`: addon Stremio-compatibile locale su `http://10.0.2.2:8099`,
  60 film, 12 poster/backdrop deterministici, 1 stream MP4 di 30 s (H.264 + 2 tracce audio AAC + 2 sottotitoli
  embedded IT/EN) + sottotitoli esterni SRT/ASS.
- `Docs/audit/fixture/bench.sh`: flow scriptato riproducibile (cold start ×3, scroll Home, apertura dettagli,
  tab, misura PSS/CPU/gfxinfo/richieste addon).
- Baseline = APK release ufficiale Nuvio `com.nuvio.app` (stesso commit, x86_64) installato in parallelo.
- Kestrel = APK release `app.kestrel.mobile` x86_64 costruito dopo le ottimizzazioni.
- PSS misurato dopo `kill -10 <pid>` (GC esplicito) per confrontare memoria viva, non solo heap allocato.

## Risultati

| Metrica | Baseline Nuvio release | Kestrel release (finale) | Note |
|---|---:|---:|---|
| Cold start (mediana di 4 sessioni da 3 run) | ~630 ms | ~563 ms | range alto: baseline 574–856 ms, Kestrel 527–774 ms; emulatore rumoroso, miglioramento indicativo ~10% |
| PSS Home dopo settle + GC | 81,3 MB | 78,2 MB | −3,1 MB (~3,8%); range baseline 81,3–86,0 MB |
| PSS dopo flow scriptato + GC | 89,4 MB | 86,5–90,1 MB | ~−3 MB; range baseline 89,4–93,2 MB |
| CPU app durante flow (~26 s) | 4.160–5.600 ms | 4.240–5.370 ms | nessuna differenza significativa misurabile sull'emulatore |
| Frame janky (gfxinfo) | 18–26 | 18–26 | sostanzialmente invariati; il flow Home non evidenzia regressioni |
| Richieste addon durante flow | 1 catalogo | **0** | cache TTL 120 s in memoria: riapertura/navigazione non rifà la richiesta |
| Richieste addon all'avvio (manifest + catalogo + hero meta) | 12 | 12 | invariato (contenuto reale necessario) |
| Player 10 s CPU / PSS | 1.630 ms / 119,4 MB | 1.710 ms / 118,0 MB | nessuna regressione; ROM deallocata/artwork ridotto |
| APK release arm64-v8a | 69,43 MB | **69,13 MB** | −0,30 MB |
| APK release armeabi-v7a | 66,55 MB | **66,25 MB** | −0,30 MB |
| APK release x86_64 | 72,53 MB | **72,23 MB** | −0,30 MB |
| APK release x86 | 72,50 MB | **rimosso** | ABI legacy non più distribuita → −72,5 MB di artefatti totali |
| Artefatti release totali | 281,0 MB (4 APK) | **207,6 MB (3 APK)** | −73,4 MB (−26%) |
| APK debug universale | 253,51 MB | **253,15 MB** | −0,36 MB |
| Test `:composeApp:testAndroidHostTest` | 2.938 test / 7 fallimenti / 14 skipped | 2.938 test / **7 fallimenti pre-esistenti invariati** / 14 skipped | nessuna nuova regressione |
| Test branding mirati (AppUrlBridge, InfusePlayback, DeviceSessionRegistration, LibraryRepository, MediaBrowser, Plex, StreamAutoPlay, SimklPkce, Newznab) | — | **tutti verdi** | aggiornati a `kestrel://` / `Kestrel` |

Fallimenti pre-esistenti (identici prima e dopo): `AndroidDownloadLifecycleTest` (3 test b/g), `DownloadSubtitlesTest`
(2 test), `SubtitleFontImportTest` (1 test).

> Limiti: emulatore con GPU host e carico variabile; misure CPU/janky ad alta varianza. Non è stato possibile
> misurare il consumo energetico reale né playback 4K/DRM/streaming su dispositivo fisico. Le ottimizzazioni
> strutturali (rimozione ricomposizione 4 Hz del player, rimozione snapshot storm mpv, cache catalogo TTL,
> riduzione buffer/bitmap/subtitle cache) sono verificate a livello di codice e tramite test funzionali, ma su
> hardware reale va eseguita una Macrobenchmark (`StartupTimingMetric`/`FrameTimingMetric`) e Perfetto.

## Verifica funzionale E2E eseguita (release Kestrel)

- [x] Onboarding locale senza account (`Continue Without Account`) e onboarding completo Nuvio (email/password + Sign In with Link) quando il backend è configurato.
- [x] Backend/account Nuvio abilitato di default (`https://api.nuvio.tv` + chiave pubblica da `/.well-known/nuvio`): login con credenziali errate restituisce `Invalid login credentials` dal server (nessuna richiesta a `localhost`), avatar catalog RPC raggiungibile.
- [x] Addon Stremio-compatibile locale: manifest, catalogo 60 item, immagini, dettaglio film, lista stream.
- [x] Playback MP4 30 s su ExoPlayer (release R8, `largeHeap` rimosso): `STATE_READY`, prima traccia video,
      avanzamento fino a fine stream, nessun crash.
- [x] 2 tracce audio rilevate (English/Italian); selezione **Italiano** → `AUDIO id=3 lang=it selected=true`.
- [x] 2 sottotitoli embedded rilevati; selezione **Italian** → `TEXT id=5 lang=it selected=true` e cues renderizzati
      a schermo (`Sottotitolo di test locale (Italiano)`).
- [x] Sottotitoli addon dal campo `subtitles` dello stream visibili nel pannello (Addons > Italian).
- [x] Navigazione Home ↔ dettagli ↔ streams ↔ player ↔ player fullscreen/landscape; tab Home/Search/Library/Profile.
- [x] Cache addon e catalogo: richieste duplicate evitate durante il flow; cache sottotitoli riutilizzata.
- [x] Build release con `debugSymbolLevel=NONE`, ABI `x86` rimossa, `largeHeap` rimosso.

Screenshot: `Docs/audit/screenshots/` (`kestrel_auth_debug.png`, `kestrel_release_home_fixture.png`,
`kestrel_release_player.png`, `kestrel_subtitle_italian.png`, `baseline_old_*.png`).

## Ottimizzazioni applicate in questo ciclo

Player/media:
- `PlayerScreenRuntimeUi`: letture dello snapshot 250 ms deferite (`displayedPositionMs` lambda, dati P2P solo in
  modalità P2P) → niente ricomposizione dell'intero albero UI 4 volte/s.
- `PlayerScreenRuntimeEffects`: effetto skip keyed sul bucket di secondo derivato, non su `positionMs` grezzo.
- ExoPlayer: ticker snapshot solo se `isPlaying`/`STATE_BUFFERING`; `DefaultLoadControl` 15 s/45 s con cap 64 MB
  (era 50 s/50 s senza cap); default buffer custom 64 MB.
- libmpv: rimosso dispatch snapshot su ogni evento `time-pos`, ticker attivo solo se non in pausa,
  `demuxer-max-bytes` 48 MB / back-cache 16 MB (era 64+64 MB), `vd-lavc-film-grain=auto`.
- Now-playing: una sola bitmap condivisa per artwork/album/display/notification (evita ~12 MB di copie).
- `SubtitleFileCache`: riuso per URL (sidecar), download parallelo max 4, cap 16 MB/file e 64 MB/128 file cache,
  timeouts espliciti.
- `VodCache` init su main thread e altri punti P2P restano documentati in `AUDIT.md`.

Rete/cache/Coil/UI/startup:
- `CatalogData`: cache TTL 120 s in memoria (LRU max 48 voci, entry max 2 MB, bypass con `forceRefresh`).
- `AddonRepository`: refresh manifest concorrenti limitati a 3 (Semaphore).
- Coil: crossfade globale off, memory cache 15%, disk cache 128 MB, timeout Ktor 30/10/20 s.
- Tema: `colorScheme`/token con `remember`; stati card style/profondità forniti una volta via CompositionLocal
  (prima 2 `collectAsState` per ogni card).
- Locale applicato una sola volta e solo se diverso; `AndroidDownloadStore` creato lazy (niente scan download
  all'avvio); `ThemeSettingsStorage.initialize` non applica più la lingua prima di `super.onCreate`.
- `NuvioApplication`/asset: icone, wordmark e splash Kestrel corallo+carbone generati da script.

Build/APK:
- Rimossi simboli nativi `debugSymbolLevel=FULL` dalla release; rimossa ABI `x86` dalle release; rimosso Gson e
  allineate versioni OkHttp/annotation; mantenuti Guava (richiesto dagli AAR Media3 locali) e RecyclerView
  (richiesto da `media3-ui PlayerView`); rimosso `largeHeap=true` (verificato con playback reale).
- Baseline profile: corretto `TARGET_PACKAGE` (`app.kestrel.mobile.benchmark`) e fatto fallire il generatore su
  journey rotte (`runJourney` rilancia). La rigenerazione completa del profilo e la riduzione delle regole R8
  larghe restano interventi successivi tracciati in `AUDIT.md` (richiedono matrice di test playback/DRM su device).

## Riproduzione

```bash
# fixture (host)
python Docs/audit/fixture/server.py 8099

# benchmark (PowerShell/Git Bash con adb in PATH)
Docs/audit/fixture/bench.sh app.kestrel.mobile \
  app.kestrel.mobile/com.nuvio.app.launcher.AppIconDefault kestrel-run

# test unitari
./gradlew :composeApp:testAndroidHostTest
```


## Cinematic UI (kestrel.3) — verifica

Restyle Core: tema charcoal/coral di default, hero full-bleed, bottom bar classica con indicatore corallo,
card con press-scale GPU, dettagli/auth rettangolari, rimossa l'analisi saliency `BackdropFocus` da Home e
Details. Test unitari: 2.938, stessi 7 fallimenti pre-esistenti (0 nuove regressioni); test mirati
`HomeHeroPagerTest`, `SettingsPagesTest`, `ThemeAccessTest` verdi. Build release ok (versionCode 168,
arm64 69.13 MB).

Nota misura: nell'ultima sessione l'emulatore host era degradato (janky frame ~93 anche sull'APK baseline Nuvio,
p50 ~27 ms su entrambi), quindi i frame janky non sono un confronto valido. Nel run back-to-back:
CPU app durante il flow **3.410 ms vs 4.580 ms** baseline, PSS Home **79,9 vs 80,3 MB**, richieste catalogo
**0 vs 1**. Il design non aggiunge dipendenze né blur/haze di default; le animazioni sono solo
`graphicsLayer`/`animateFloatAsState` e l'analisi saliency è stata rimossa.


## Home customization, Settings, Details & Sources (kestrel.4)

- Aggiunta una nuova code path di test per i conteggi dei filtri sorgenti (Player/Streams).
- Suite completa: **2.939 test, stessi 7 fallimenti pre-esistenti, 0 nuove regressioni**.
- Test mirati Astra: Settings/Theme/HomeCatalog (32 test), Streams/Details/Player/Settings/HomeHero (270 test in 38 suite) verdi.
- Verifica visuale emulata: Customize Home (hero + Settings), Settings root, Details, Streams con fixture a 1 provider
  (conteggi "All 1" / "Kestrel Local Test 1", header gruppo con count, prima sorgente evidenziata, Play corallo).
- Nessuna nuova dipendenza; solo UI/Compose e 2 stringhe (EN/IT) aggiunte.


## Battery, memory & freeze hardening (kestrel.5)

- Task review: `Docs/audit/astra-perf-review.md` (GPT-6.3 Astra medium): 9 P1 + 9 P2; implementati in questo ciclo
  PERF-02/04/06/07/08/09/11/12/16 e test `BoundedLruCacheTest`.
- Suite completa dopo le modifiche: **2.942 test, 6 fallimenti pre-esistenti** (era 7; risolto
  `SubtitleFontImportTest`; restano i 4 `AndroidDownloadLifecycleTest` + 2 `DownloadSubtitlesTest` legati a
  persistenza download/URI locali su host Windows/Robolectric), **0 nuove regressioni**.
- Verifica playback release: fixture MP4 30 s, ExoPlayer READY, 2 tracce audio + 2 sottotitoli, prima traccia
  riprodotta; `VodCache` lazy e focus audio non hanno introdotto crash.
- Task rimandati con criteri di accettazione tracciati nel report: PERF-01, 03, 05, 10, 13, 14, 15, 17, 18.
