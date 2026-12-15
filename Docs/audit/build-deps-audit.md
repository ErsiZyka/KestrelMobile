# NuvioMobile Build / APK / Dependency / Native / Performance Audit

**Repository:** `C:/Users/ersi/Projects/NuvioMobile`
**Audit scope:** Gradle build configuration, APK/packaging settings, dependency resolution and hygiene, native libraries/AAR contents, baseline profiles, manifests, ProGuard/R8 rules, CI release workflow, and iOS build hardening.
**Date:** 2026-06-04 (workspace snapshot)
**Evidence method:** Direct file reads; `unzip -l` on `composeApp/libs/*.aar`, the cached `mpv-android-lib` AAR, and the downloaded `sherpa-onnx-1.13.8.aar`; inspection of `androidApp/build/intermediates/merged_native_libs/fullDebug`; offline Gradle dependency resolution (`:androidApp:dependencies --configuration fullReleaseRuntimeClasspath`); baseline-profile line/class/overlap analysis; `git log --stat`; source searches. No release APK/AAB exists in the workspace, so APK sizes below are measured from the merged native payload and AAR contents, not from a signed release APK.

---

## Executive Summary

1. **Native payload is the dominant size/performance risk.** The merged `fullDebug` native tree is **438,843,808 bytes (418.6 MiB) across 4 ABIs**; per-ABI totals are **arm64-v8a 104.2 MiB**, **armeabi-v7a 85.4 MiB**, **x86 112.1 MiB**, **x86_64 116.8 MiB**. `sherpa-onnx` alone contributes a 15–26 MiB `libonnxruntime.so` per ABI plus a 3.4–5.4 MiB JNI library; MPV/FFmpeg contributes ~30 MiB/ABI; `libnuvio_engine` ~11 MiB/ABI; `libnuvio_usenet.so` ~11–12 MiB/ABI.
2. **Release packaging is configured to maximize size and install cost:** `ndk.debugSymbolLevel = "FULL"` for release, `keepDebugSymbols` for the Usenet executable, and `jniLibs.useLegacyPackaging = true` for every native library (all extracted on install).
3. **Baseline profiles are bloated, stale, and duplicated.** The repo tracks 1.4 MB `src/main/baseline-prof.txt` plus 6.9 MB `baseline-prof.txt` and 5.7 MB `startup-prof.txt` (12.6 MB/117k lines of profiles total). The startup profile has 12,772 class rules and overlaps 52,760 of 54,419 lines (97%) with the full baseline profile; only 2,596 rules are app classes. The generated profile was last committed before later app commits, while the old `baseline-prof.txt` is still present.
4. **R8 shrink/optimization is largely disabled for large libraries:** `io.github.jan.supabase.**`, `io.ktor.**`, `androidx.media3.**`, `com.google.android.exoplayer2.**`, `com.nuvio.app.features.player.PlayerScreenKt`, `StreamsScreenKt`, `features.plugins.**`, `features.p2p.**`, and `com.nuvio.engine.**` are all kept with `{ *; }`.
5. **Dependency hygiene issues are real but secondary:** Gson is completely unused in source; `okhttp:4.12.0` and `annotation-experimental:1.3.1` are stale pins overridden by resolution (to 5.3.2 and 1.4.1); Ktor resolves a 3.4.0/3.4.1 mix; `kotlin-reflect:2.3.10` is mixed with Kotlin 2.4.10; `material-icons-extended` pulls a 35 MB AAR for 144 distinct icons.
6. **Security/configuration gaps:** Android permits cleartext to every host (`usesCleartextTraffic=true` + NSC `base-config cleartextTrafficPermitted=true`); iOS disables ATS globally (`NSAllowsArbitraryLoads=true`), lacks a privacy manifest and export-compliance key, and its Release Xcode configuration signs with `Apple Development` and enables previews/development assets.

No **P0** (release-blocking crash/data-loss) findings were identified in the inspected configuration. Highest-priority actions are the native size/symbol/packaging issues (P1), baseline profile cleanup (P1), R8 rule tightening (P1), and cleartext/ATS scoping (P1 security).

---

## 1. Findings

### P1 — Native libraries dominate APK size (85–117 MiB per ABI; 418.6 MiB universal)

- **Severity:** P1
- **File:line / evidence:**
  - `composeApp/build.gradle.kts:502` (`sherpa-onnx` AAR), `:515` (`nuvio-libass`), `:529-534` (Guava, Media3, MPV, `libs/lib-*.aar`), `:533` (`mpv-android-lib`).
  - `androidApp/build.gradle.kts:97` (Usenet jniLibs), `:112` (only `libsherpa-onnx-c-api.so`/`-cxx-api.so` excluded), `:113-119` (`pickFirsts`).
  - Measured `androidApp/build/intermediates/merged_native_libs/fullDebug/mergeFullDebugNativeLibs/out/lib/<abi>/*.so`.

| ABI | Total native bytes | MiB |
|---|---:|---:|
| arm64-v8a | 109,303,848 | 104.2 |
| armeabi-v7a | 89,541,920 | 85.4 |
| x86 | 117,534,608 | 112.1 |
| x86_64 | 122,463,432 | 116.8 |
| **All 4 ABIs (universal)** | **438,843,808** | **418.6** |

Largest arm64 contributors (bytes):

| Library | Size | Source |
|---|---:|---|
| `libonnxruntime.so` | 22,249,560 | `sherpa-onnx-1.13.8.aar` (Audio Sync) |
| `libmpv.so` | 15,609,328 | `mpv-android-lib:0.2.2` |
| `libavcodec.so` | 12,526,520 | `mpv-android-lib` |
| `libnuvio_usenet.so` | 11,490,688 | `native/usenet` generated prebuilt |
| `libnuvio_engine.so` | 11,089,160 | `lib-nuvio-engine-android-0.1.8.aar` |
| `libc++_shared.so` | 9,485,032 | `mpv-android-lib` |
| `libsherpa-onnx-jni.so` | 4,771,760 | `sherpa-onnx-1.13.8.aar` |
| `libffmpegJNI.so` | 4,765,104 | `lib-decoder-ffmpeg-release.aar` |
| `libavfilter.so` | 4,352,992 | `mpv-android-lib` |
| `libavformat.so` | 3,434,680 | `mpv-android-lib` |
| `libasskt.so` | 3,101,848 | `nuvio-libass-release.aar` |
| `libgav1JNI.so` | 1,632,320 | `lib-decoder-av1-release.aar` |
| `libmpeghJNI.so` | 796,296 | `lib-decoder-mpegh-release.aar` |
| `libquickjs.so` | 962,008 | `quickjs-kt-android-1.0.5-nuvio.aar` |

- **Problem:** Four large native stacks are bundled in every variant and every ABI. Only the C/C++ API libraries of sherpa-onnx are excluded; the biggest library (`libonnxruntime.so`, 15.4–26.5 MB/ABI) remains. `mpv-android-lib` also ships a 6.35 MB `assets/subfont.ttf` (one shared copy, included in the 198.7 MB unzipped AAR). The `libs/lib-*.aar` directory is 40 MB of committed binaries (see P3 finding).
- **Expected size/perf impact:** arm64 install payload alone is ~104 MiB of native code; universal debug builds are ~419 MiB native before DEX/resources. This increases APK download/install time, storage, OTA size, and Play internal size pressure, and slows incremental packaging/stripping. Loading many native libraries also increases process memory and `mmap`/relocation time.
- **Recommendation:** Produce a per-ABI size budget in CI; drop `x86` for release; gate `sherpa-onnx` (Audio Sync) behind a dynamic feature/on-demand module or download-at-first-use (it is optional user functionality); evaluate a smaller onnxruntime build or a model/runtime split; check whether `mpv-android-lib`'s bundled `subfont.ttf` is actually used; consider stripping unused FFmpeg components in the MPV build. Measure with `./gradlew :androidApp:assembleFullRelease` and `apkanalyzer`/`unzip -l` per APK.

### P1 — `ndk.debugSymbolLevel = "FULL"` plus `keepDebugSymbols` bloats release APKs

- **Severity:** P1
- **File:line:** `androidApp/build.gradle.kts:148-150` (`debugSymbolLevel = "FULL"` in `release`), `androidApp/build.gradle.kts:110` (`keepDebugSymbols += "**/libnuvio_usenet.so"`).
- **Problem:** The release build keeps full native debug symbols in APK output instead of stripping to a symbol table or none. `keepDebugSymbols` further prevents AGP from stripping the Usenet executable. The release workflow publishes APKs, not an App Bundle (`android-release.yml:202-209`), so symbols are shipped to users. Meanwhile Sentry native symbol upload is explicitly disabled (`androidApp/build.gradle.kts:195-196`).
- **Expected size/perf impact:** Full symbols on already-large unstripped/stripped native libraries can multiply the native section size by several times (tens to hundreds of MiB per ABI in the worst case), increase APK download/install cost, and expose internal symbol names. This is pure waste for users; crash symbolication should use uploaded symbols, not shipped symbols.
- **Recommendation:** Set `debugSymbolLevel = "NONE"` for release APKs (or `SYMBOL_TABLE` only if Play Console native crash reporting requires it). Archive native symbols as a separate CI artifact (and upload to Sentry if native reporting is desired). Remove `keepDebugSymbols` unless the Usenet checksum requirement truly needs the exact prebuilt bytes; if so, verify the Go binary is built with `-s -w` (it is in `native/usenet/android.gradle.kts:143-144`) and document the size delta. Measure with `assembleFullRelease` and compare `lib/` entries.

### P1 — `jniLibs.useLegacyPackaging = true` extracts every native library on install

- **Severity:** P1
- **File:line:** `androidApp/build.gradle.kts:106-108`.
- **Problem:** `useLegacyPackaging = true` applies to all native libraries, not just `libnuvio_usenet.so`. The comment says it is needed so the Usenet executable can run from `nativeLibraryDir`, but it also forces extraction of MPV/FFmpeg/onnxruntime/engine/decoder libraries.
- **Expected size/perf impact:** Installed footprint increases by the full uncompressed native payload (~104 MiB arm64, ~85–117 MiB per ABI) in addition to the APK; install/update time and storage increase significantly, and direct `mmap` from the APK (shared, uncompressed pages) is lost. For a 4-ABI universal debug APK this means ~419 MiB extracted. This is the single largest install-time/storage cost after native payload size itself.
- **Recommendation:** Determine whether the Usenet engine must be an executable in `nativeLibraryDir` for all flavors/variants. Options: (a) keep `useLegacyPackaging=true` only for the variant/flavor that truly needs it and disable it elsewhere; (b) make Usenet an optional downloaded/dynamic-feature component; (c) if Usenet is required, document the tradeoff and exclude unused ABIs to limit extraction. Track install size (`adb shell pm path` + `du`) in CI.

### P1 — R8 keep rules disable shrinking/optimization for Media3, Ktor, Supabase, plugins, P2P, and huge Compose screens

- **Severity:** P1
- **File:line:** `composeApp/proguard-rules.pro:15-16` (`io.github.jan.supabase.**`, `io.ktor.**`), `:39-46` (`com.dokar.quickjs.**`, `features.plugins.**`, `features.p2p.**`, `com.nuvio.engine.**`), `:31-36` (`StreamsScreenKt`, `PlayerScreenKt` and all inner classes), `:52-55` (`androidx.media3.**`, `com.google.android.exoplayer2.**`), `:57-58` (`is.xyz.mpv.**`), `:67-68` (`com.k2fsa.sherpa.onnx.**`).
- **Problem:** Whole-package `{ *; }` keeps preserve every class, method, field, and name for very large dependency trees and for the largest Compose screen classes. R8 cannot remove unused Media3 decoders/UI, unused Ktor engines/plugins, unused Supabase modules, or unused plugin/P2P code, and cannot optimize/rename hot Compose methods. `com.google.android.exoplayer2.**` is legacy and likely not present at all in Media3 1.8.0, but still adds a broad keep rule. `-keepattributes *Annotation*`, `Signature`, `InnerClasses`, `EnclosingMethod`, `RuntimeVisibleAnnotations` also retains large metadata pools.
- **Expected size/perf impact:** Tens of MiB of DEX can remain reachable in release; startup/dex2oat work grows; R8 optimization (inlining, class merging, string dedup) is blocked for app player/streams hot paths, potentially hurting startup/jank; debug/proguard mapping analysis gets noisier. The `isShrinkResources = minifyRelease` setting (`androidApp/build.gradle.kts:141-142`) cannot compensate for code kept in DEX.
- **Recommendation:** Replace `{ *; }` with targeted `-keepnames`/`-keepclassmembers` rules; let `kotlinx.serialization` consumer rules and Supabase's own consumer rules handle serializers; keep only reflective entry points (e.g., JNI classes/methods and ServiceLoader entries). Remove the legacy `com.google.android.exoplayer2.**` rule if unused. Test with `./gradlew :androidApp:assembleFullRelease` plus smoke tests, and inspect `mapping.txt`/`usage.txt`/APK DEX size before/after. Avoid keeping entire `PlayerScreenKt`/`StreamsScreenKt` unless a specifically documented R8 verifier bug requires it.

### P1 — Baseline profiles: 12.6 MB of duplicated/stale profiles; startup profile is 97% of baseline

- **Severity:** P1
- **File:line / evidence:**
  - `androidApp/build.gradle.kts:100` adds `src/main/generated/baselineProfiles`.
  - `androidApp/build.gradle.kts:185-190`: `automaticGenerationDuringBuild = false`, `saveInSrc = true`, `mergeIntoMain = true`, `baselineProfileOutputDir = "generated/baselineProfiles"`.
  - `baselineprofile/src/main/kotlin/com/nuvio/baselineprofile/BaselineProfileGenerator.kt:18` (`HOME_SETTLE_MS = 6_000L`), `:31-38` (startup collect with `launchHome()`), `:39-50` (journey collect), `:57-62` (`launchHome` sleeps 6 s after `startActivityAndWait`).
  - `baselineprofile/build.gradle.kts:26-28` (`useConnectedDevices = true`).

Measured profile facts:

| File | Bytes | Lines | Class rules (`^L`) | App classes (`com/nuvio/app`) |
|---|---:|---:|---:|---:|
| `androidApp/src/main/baseline-prof.txt` (old/stale) | 1,420,720 | 11,375 | — | 355 |
| `androidApp/src/main/generated/baselineProfiles/baseline-prof.txt` | 6,948,108 | 62,630 | 12,745 | 2,596 |
| `androidApp/src/main/generated/baselineProfiles/startup-prof.txt` | 5,751,242 | 54,418 | 12,772 | 2,597 |

- **Problem:**
  1. **Duplicated/stale profile sources.** Both the default `src/main/baseline-prof.txt` (1.4 MB, last touched by older commits `4b0ebd92`/`bb1a5ffa`) and the explicitly added `src/main/generated/baselineProfiles` exist. The generated files were committed in `56abfaaa` and not regenerated after later changes (`git log` shows no later commit to `generated/baselineProfiles`), while the old file coexists. At minimum 1.4 MB is stale dead weight; if AGP consumes both, stale rules are merged.
  2. **Startup profile pollution.** `startup-prof.txt` has 12,772 class rules—actually slightly more than the full baseline’s 12,745—and overlaps 52,760 of its 54,419 lines (97%) with `baseline-prof.txt`. It includes 1,847 generated Compose-resource accessor classes, 1,033 `kotlin.reflect.jvm` classes, 619 `io.sentry` classes, 478 `io.ktor` classes, and 263 `okhttp3` classes. `includeInStartupProfile = true` is applied to `launchHome()`, which waits 6 seconds and lets home content/network/background work load, so nearly the entire profile is declared “startup”.
  3. **Coverage/quality.** Only 2,596 of 12,745 class rules are app classes (`com/nuvio/app`); 1,847 are `nuvio.composeapp.generated.resources`; the generator only visits home/hero details/poster details/tabs and never the player, library, search, downloads, plugins, or Usenet journeys. `runJourney` swallows all failures (`BaselineProfileGenerator.kt:64-70`), so a broken journey silently produces a partial profile.
  4. **Repository bloat.** `56abfaaa` added 117,050 lines of generated baseline files (13 MB generated + 1.4 MB old = 14.1 MB raw). They are not in `.gitignore` and are not Git LFS. `saveInSrc=true` and `mergeIntoMain=true` make every regeneration a large source commit.
- **Expected size/perf impact:** Large baseline/startup profiles are compiled into `baseline.prof`/`startup-prof` assets in the APK, increasing APK size and install/OTA size; over-broad startup profiles increase dex2oat/startup compilation work and can increase cold-start time/memory instead of reducing it. Missing player/library journeys leave the hottest screen unprofiled. Stale rules waste profile space and may reference removed/renamed classes.
- **Recommendation:**
  - Delete the stale `androidApp/src/main/baseline-prof.txt` and keep exactly one canonical location/output path; align `baselineProfileOutputDir` with the source set directory (`src/main/generated/baselineProfiles`) and avoid `saveInSrc` + `mergeIntoMain` duplication. Do not commit raw generated profiles unless required; if committed, use Git LFS and enforce a size budget.
  - Split generation into (a) a short startup-only block (`pressHome`, `startActivityAndWait`, wait for first frame/idle; no 6 s sleep, no network/home content) and (b) separate journey jobs for home/details/player/library/search/downloads. Lower `MAX_ITERATIONS`/`STABLE_ITERATIONS` only after verifying stability; fail the job if any journey throws instead of swallowing exceptions; add player and at least one background/download flow.
  - Add a CI check that regenerates the profile and fails on stale diff or excessive size (e.g., max rules/MB), and verify with `adb shell cmd package dump-profiles`/macrobenchmark that startup actually improves.

### P1 — Cleartext traffic is allowed globally on Android

- **Severity:** P1 (security)
- **File:line:** `androidApp/src/main/AndroidManifest.xml:22` (`android:usesCleartextTraffic="true"`), `composeApp/src/androidMain/res/xml/network_security_config.xml:2-9` (`<base-config cleartextTrafficPermitted="true">` for all domains).
- **Problem:** Every host is permitted over HTTP, and the manifest attribute is redundant given the network security config. Trust anchors are limited to system + ISRG roots (good; no user CAs), but cleartext is global.
- **Expected size/perf impact:** No APK size/CPU benefit from enabling it; security/regression impact: MITM/credential leakage risk on HTTP addon/trailer/API traffic, security-scanner warnings, and Play policy risk. If arbitrary user-configured HTTP stream URLs must work, the app still needs an explicit, documented policy.
- **Recommendation:** Set `<base-config cleartextTrafficPermitted="false">`, remove the redundant `usesCleartextTraffic` attribute, and add scoped `domain-config` exceptions only for specific local/legacy endpoints if needed. If arbitrary HTTP stream URLs are a required product feature, consider an explicit user opt-in and document the exception; never allow cleartext for Supabase/auth/tracking endpoints. Verify with `adb shell dumpsys package`/Network Security Config tests.

### P1 — iOS App Transport Security is globally disabled

- **Severity:** P1 (security)
- **File:line:** `iosApp/iosApp/Info.plist:56-60` (`NSAppTransportSecurity` → `NSAllowsArbitraryLoads = true`).
- **Problem:** ATS is disabled for every domain, allowing arbitrary HTTP loads from the app.
- **Expected size/perf impact:** No performance benefit; security/privacy risk (MITM, mixed-content, App Store review scrutiny). `NSLocalNetworkUsageDescription` exists (`Info.plist:54`), but arbitrary loads are not scoped to local networking.
- **Recommendation:** Set `NSAllowsArbitraryLoads=false`; use `NSAllowsLocalNetworking=true` for local media servers and `NSExceptionDomains` for any known HTTP hosts, or require HTTPS for cloud APIs. If user-supplied HTTP streams require it, evaluate `AVPlayer`/custom loader behavior and document an explicit exception; test against HTTP/HTTPS fixtures.

### P2 — `largeHeap="true"` masks memory issues

- **Severity:** P2
- **File:line:** `androidApp/src/main/AndroidManifest.xml:20`.
- **Problem:** The app requests the largest heap class on every device. This is typically a workaround for image/video buffer pressure or leaks; it increases the heap ceiling and can worsen GC pauses/memory pressure and LMK behavior, and hides leaks from normal testing.
- **Expected size/perf impact:** No APK size change, but potentially higher peak RSS, longer GC pauses, lower available memory for other apps, and delayed discovery of leaks. Video players with 4K/FFmpeg buffers may need explicit memory tuning rather than a global large heap.
- **Recommendation:** Remove `largeHeap` and measure cold-start/playback on low-RAM devices; fix large bitmap/Compose/player allocations (image downsampling, buffer size, release on background); if a specific feature truly needs it, document the reason and monitor heap/GC in profile builds.

### P2 — Per-ABI splits only apply to `assemble*Release`; debug/benchmark builds are universal, and x86 is kept in release

- **Severity:** P2
- **File:line:** `androidApp/build.gradle.kts:127-134` (`isEnable = buildsReleaseApks`, `include("armeabi-v7a", "arm64-v8a", "x86", "x86_64")`, `isUniversalApk = false`); `:48-51` (`requestedTaskNames` check).
- **Problem:** `assembleFullDebug`/`assembleFullBenchmark` do not end in `Release`, so splits are disabled and CI PR builds (`pr-full-debug-build.yml:46`, artifact path `androidApp/build/outputs/apk/full/debug/androidApp-full-debug.apk`) produce a 4-ABI ~419 MiB-native universal APK. Release APKs include `x86`, an obsolete 32-bit emulator ABI, creating an extra ~112 MiB-native artifact. `isEnable` also does not help `bundle*` (AAB would split automatically) and is fragile if task names change.
- **Expected size/perf impact:** Debug/PR builds are much slower to install and upload, and the CI artifact is huge. x86 release adds an unnecessary ~112 MiB-native APK and build/strip time. Release arm64 users still get a large native payload because all libraries are present in that ABI (see P1 finding).
- **Recommendation:** For debug/dev builds, restrict to `arm64-v8a` (and optionally `x86_64` only for emulator CI) via `ndk.abiFilters` or splits; remove `x86` from release splits unless there is a concrete device requirement; consider building an App Bundle for Play and using per-ABI APKs for sideload only; make split enablement variant-based rather than task-name-string based.

### P2 — Baseline profile target package collides with debug app; hardcoded target is fragile

- **Severity:** P2
- **File:line:** `baselineprofile/src/main/kotlin/com/nuvio/baselineprofile/BaselineProfileGenerator.kt:16` (`TARGET_PACKAGE = "com.nuviodebug.com"`), `androidApp/build.gradle.kts:170-175` (both `debug` and `benchmark` set `applicationId = "com.nuviodebug.com"`), `androidApp/build.gradle.kts:70` (release `com.nuvio.app`), `baselineprofile/build.gradle.kts:14-18` (`missingDimensionStrategy("distribution","full")`, `targetProjectPath=":androidApp"`, self-instrumenting).
- **Problem:** The generator targets the benchmark/debug package, while the production app is `com.nuvio.app`. The value happens to match the `benchmark` variant because `onVariants` sets both debug and benchmark to the same `com.nuviodebug.com`. That means: (a) debug and benchmark APKs share the same package and debug signing key, so installing one replaces/clears the other and a connected-device profile run can target the wrong build/data; (b) the package constant is duplicated outside Gradle and will silently break if IDs change; (c) `useConnectedDevices = true` makes the profile dependent on external device state; (d) the playstore distribution is never profiled (`missingDimensionStrategy` forces `full`).
- **Expected size/perf impact:** A wrong/stale profile can be collected (or regeneration fails silently in manual runs), causing suboptimal startup and stale profile artifacts; debug/benchmark package collision wastes dev time. No direct APK size impact beyond profile bloat.
- **Recommendation:** Give benchmark a distinct application ID (e.g., `com.nuvio.benchmark`) and derive the package name in the generator from a build config/instrumentation argument or Gradle-generated `BuildConfig` constant; run profile generation in a controlled CI job (or at least fail loudly if package mismatch); add a playstore profile/benchmark check if that distribution ships.

### P2 — Media3/local AAR dependency model is fragile: dead declarations, global excludes, manual Guava/RecyclerView, `pickFirsts`

- **Severity:** P2
- **File:line:** `composeApp/build.gradle.kts:517-528` (Media3 aliases), `:529-532` (hardcoded Guava/Media3/annotation), `:534` (`fileTree("libs", "lib-*.aar")`), `:619-625` (global `configurations.all` excludes of Media3 modules); `gradle/libs.versions.toml:82-94` (aliases); `androidApp/build.gradle.kts:113-119` (`pickFirsts` for `libc++_shared`, `libavcodec`, `libavutil`, `libswscale`, `libswresample`).
- **Problem:**
  - The globally excluded Media3 modules make several declarations dead: lines 518 (`exoplayer-hls`), 522 (`datasource`), 523 (`datasource-okhttp`), 526 (`common`), 528 (`extractor`), plus `libs.androidx.media3.exoplayer`/`ui` aliases, are excluded from every configuration or never resolved. Stock `media3-exoplayer-dash`, `-smoothstreaming`, `-rtsp`, `-decoder`, `-session`, `-container`, `-database`, and `-effect` remain at 1.8.0 while `common`/`exoplayer`/`hls`/`datasource`/`extractor`/`ui` come from local AARs (verified in resolved dependency graph: only `dash`, `smoothstreaming`, `rtsp`, `decoder`, `session`, `container`, `database`, `effect` appear under `androidx.media3`).
  - Local AARs have no POM/module metadata. The build manually adds `guava:33.3.1-android` and `recyclerview:1.4.0` (and `annotation-experimental`); verification shows `lib-common-release.aar` has 497 `com/google/common` references, `lib-exoplayer` 937, `lib-extractor` 212, `lib-datasource` 67, `lib-exoplayer-hls` 95; `lib-ui` has 41 `androidx/recyclerview` references. So Guava/RecyclerView are currently needed, but the requirement is invisible in the AARs and will drift.
  - `pickFirsts` silently chooses one copy of FFmpeg libraries and `libc++_shared`; if two AARs ship different FFmpeg/NDK/STL builds, ABI/config mismatches can appear at runtime rather than at build time. `libc++_shared` alone is ~7.6–9.5 MB/ABI.
  - `media3-database`/`media3-effect` are pinned as hardcoded `1.8.0` instead of catalog aliases, and `annotation-experimental:1.3.1` is older than the resolved 1.4.1.
- **Expected size/perf impact:** A future Media3 upgrade can silently mix AAR classes/stock modules (NoSuchMethodError/duplicate classes) or drop required Guava/RecyclerView transitives, causing runtime crashes; `pickFirsts` can hide binary incompatibility; duplicate/unused Media3 modules add DEX/APK size.
- **Recommendation:** Publish/consume the custom Media3 AARs from a real Maven repository with POM/consumer rules (or generate Gradle module metadata) so transitive dependencies (`guava`, `recyclerview`, `annotation`) are declared automatically; eliminate global `configurations.all` excludes in favor of per-dependency exclusions or a consistent local-Media3 module namespace; remove dead Media3 declarations; move hardcoded versions to `libs.versions.toml`; verify FFmpeg/STL duplicates with `./gradlew :androidApp:dependencies` and `./gradlew :androidApp:assembleFullRelease --warning-mode all`; test each ABI runtime (especially 16 KB page alignment and executable Usenet).

### P2 — Unused Gson dependency; stale OkHttp/annotation pins; version drift (Ktor 3.4.0/3.4.1, `kotlin-reflect` 2.3.10 vs Kotlin 2.4.10)

- **Severity:** P2
- **File:line / evidence:**
  - `composeApp/build.gradle.kts:513` (`com.google.code.gson:gson:2.11.0`): **zero** `com.google.gson`/`Gson` references in all source (`grep` across `composeApp/src`, `androidApp/src`, `native`), and baseline profile has **0** `com/google/gson` class rules (Sentry vendors its own shaded `io.sentry.vendor.gson`, not the Gson artifact).
  - `composeApp/build.gradle.kts:510` (`okhttp:4.12.0`): resolved graph shows `com.squareup.okhttp3:okhttp:4.12.0 -> 5.3.2`; Ktor 3.4.1 pulls `okhttp-jvm:5.3.2` (`ktor-client-okhttp-jvm` POM), and `mockwebserver:5.3.2` (line 547) matches 5.x. The 4.12.0 declaration is dead/misleading, not a runtime duplicate.
  - `composeApp/build.gradle.kts:532` (`annotation-experimental:1.3.1`): resolved to `1.4.1` (`1.3.1 -> 1.4.1`); stale pin.
  - `composeApp/build.gradle.kts:530-531` hardcoded `media3-database/effect:1.8.0`.
  - `gradle/libs.versions.toml:25` Kotlin `2.4.10`; resolved graph has `org.jetbrains.kotlin:kotlin-reflect:2.3.10` (from Supabase auth/cryptography chain), with only `kotlin-stdlib` upgraded to 2.4.10.
  - Ktor resolved graph has **13** `io.ktor:*:3.4.0` entries, including `ktor-client-content-negotiation(-jvm)`, `ktor-client-websockets(-jvm)`, `ktor-serialization-kotlinx-json(-jvm)`, `ktor-serialization-kotlinx(-jvm)`, while `ktor-client-core`, `ktor-client-okhttp`, `ktor-serialization` resolve to 3.4.1.
  - `composeApp/build.gradle.kts:572` `compose.materialIconsExtended` resolves to `org.jetbrains.compose.material:material-icons-extended:1.7.3` → `androidx.compose.material:material-icons-extended-android:1.7.6` (35 MB AAR). Source uses 352 `Icons.*` references but only **144 distinct** icon names.
- **Problem:** Gson is unused dead weight. Stale OkHttp/annotation pins are harmless at runtime today because resolution upgrades them, but they mislead maintainers and break if Ktor/catalog changes; `kotlin-reflect` is a version behind the Kotlin compiler while being heavily used (1,033 `kotlin.reflect.jvm` classes in the baseline profile); Ktor modules are split across patch versions, which can cause internal API/ABI mismatches; Material Icons Extended pulls a 35 MB artifact to use 144 icons.
- **Expected size/perf impact:** Gson ~280 KB + no transitive benefit; 35 MB Material Icons AAR increases dependency download, IDE indexing, debug APK size, and compile/build time (R8 can shrink unused icons in release, but only after full DEX processing); `kotlin-reflect` contributes ~1k classes and likely 1.5–2+ MB DEX plus startup reflection cost; Ktor version mixing is a latent runtime-crash risk; stale pins make dependency audits unreliable.
- **Recommendation:** Remove Gson (verify no reflection/JS usage); replace OkHttp 4.12.0 with a catalog alias at 5.3.2 (or remove if Ktor/Media3 supply it), remove `annotation-experimental` direct pin, add catalog aliases for Media3 database/effect; add `resolutionStrategy`/constraints or a Ktor BOM to force all `io.ktor` modules to 3.4.1 and `kotlin-reflect` to 2.4.10 (or exclude reflection if Supabase serialization does not need it—test); use `material-icons-core` plus the 144 selected vectors/custom icons instead of extended, or at minimum exclude extended from release/debug variants that do not need it.

### P2 — `sherpa-onnx` Audio Sync runtime ships a 48 MB AAR / 127.9 MB unzipped, including 15–26 MB `libonnxruntime.so` per ABI

- **Severity:** P2 (part of P1 native finding; called out separately for actionability)
- **File:line:** `composeApp/build.gradle.kts:502` (`implementation(files(sherpaOnnxAar)...)`), `:379-384` (version 1.13.8 + SHA-256), `androidApp/build.gradle.kts:112` (only c-api/cxx excluded).
- **Evidence:** `composeApp/build/audio-sync/sherpa-onnx-1.13.8.aar` is 48 MB; unzipped 127,879,717 bytes. Per ABI: arm64 `libonnxruntime.so` 22,249,560 + `libsherpa-onnx-jni.so` 4,771,760 (c-api 4,465,168/cxx 440,688 excluded); armeabi-v7a onnx 15,359,592 + jni 3,428,780; x86 onnx 26,491,148 + jni 5,358,928; x86_64 onnx 25,581,120 + jni 5,201,192. After packaging excludes, arm64 still pays ~27.0 MB for Audio Sync.
- **Problem:** The exclusion removes only the C/C++ API duplicates, not the dominant ONNX runtime. Audio Sync is a specialized feature; shipping it in every APK/ABI is expensive.
- **Expected size/perf impact:** ~27 MB arm64 (~19–32 MB per ABI) directly in APK/install; large `libonnxruntime.so` also increases load/memory when Audio Sync is used and build/packaging time.
- **Recommendation:** Make Audio Sync a dynamic feature/on-demand download (or at least exclude it from variants/devices that do not support it); evaluate a smaller ONNX Runtime build or a lighter ASR runtime; keep the SHA-256 pin, and add a per-ABI native budget check in CI.

### P2 — Sentry native symbolication and ProGuard mapping upload are not guaranteed in release

- **Severity:** P2
- **File:line:** `androidApp/build.gradle.kts:192-205` (`includeProguardMapping = true`, `autoUploadProguardMapping = sentryMappingUploadEnabled`, `uploadNativeSymbols = false`, `autoUploadNativeSymbols = false`, `includeNativeSources = false`, `autoUploadSourceContext = false`, `ignoredBuildTypes = debug, benchmark`); `composeApp/build.gradle.kts:517` (`sentry-android`); `composeApp/src/androidMain/kotlin/com/nuvio/app/core/diagnostics/SentryInitializer.kt:53-86` (Sentry init; NDK enabled by default when `sentry-android-ndk` is present); `.github/workflows/android-release.yml:163-204` (only `NUVIO_LOCAL_PROPERTIES_BASE64`/keystore secrets validated; no `SENTRY_*` required-property check).
- **Problem:** `sentry-android-ndk` is bundled (adds ~0.5–0.8 MB native `libsentry.so`/`libsentry-android.so` per ABI), so native crashes can be captured, but native symbol uploads are explicitly disabled. ProGuard mapping upload only occurs if `SENTRY_AUTH_TOKEN`/`SENTRY_ORG`/`SENTRY_PROJECT` are present in env or the base64 `local.properties`; the release workflow does not validate them, so CI can silently ship an un-deobfuscated release. `sentry-android-replay` is also bundled (~327 KB AAR) although replay is not explicitly configured in `SentryInitializer` (defaults should keep it off, but it remains on the classpath until R8 shrinks it).
- **Expected size/perf impact:** Native `libsentry` adds ~1–1.6 MB per ABI and DEX classes; unsymbolicated native crashes/obfuscated Java crashes make production debugging slow; replay dependency adds dead classes/build time if unused.
- **Recommendation:** Either enable `uploadNativeSymbols`/`autoUploadNativeSymbols` (and provide `SENTRY_AUTH_TOKEN`, org, project in CI with explicit validation) or drop `sentry-android-ndk` if native crash reporting is not used; add `SENTRY_*` to the release workflow’s required property list and fail if `autoUploadProguardMapping` is disabled for release; exclude `sentry-android-replay` if replay is not enabled.

### P2 — iOS hardening/configuration gaps: no privacy manifest, no export-compliance key, Release signing with development identity, previews enabled

- **Severity:** P2
- **File:line / evidence:**
  - `iosApp/iosApp/Info.plist` (no `ITSAppUsesNonExemptEncryption`, no privacy manifest; `find iosApp -iname '*privacy*' -o -iname '*.entitlements' -o -iname '*.xcprivacy'` returns nothing).
  - `iosApp/iosApp.xcodeproj/project.pbxproj:540-544` (Release app config: `CODE_SIGN_IDENTITY = "Apple Development"`, `DEVELOPMENT_TEAM = 8QBDZ766S3`, `DEVELOPMENT_ASSET_PATHS = "iosApp/Preview Content"`, `ENABLE_PREVIEWS = YES`), `:528` (`ARCHS = arm64`), `:562` (`PRODUCT_BUNDLE_IDENTIFIER = com.nuvio.media`; store.json confirms this is the intended release ID).
  - `iosApp/Configuration/Config.xcconfig:3-6` (`TEAM_ID=` empty; `PRODUCT_BUNDLE_IDENTIFIER=com.nuvio.app.Nuvio$(TEAM_ID)` inconsistent with per-target `com.nuvio.media`/`com.nuvio.app`; `PRODUCT_NAME=Nuvio`).
  - `iosApp/iosApp/Info.plist:83-84` and `project.pbxproj:549` (`UIApplicationSupportsIndirectInputEvents = NO`).
  - `scripts/build-ios-ipa.sh:52-57` builds with `CODE_SIGNING_ALLOWED=NO`, `CODE_SIGNING_REQUIRED=NO`; CI `ios-test-build.yml` only produces unsigned validation IPAs, so the Release `Apple Development` setting is not exercised there but will affect local archives/CI signing flows.
- **Problem:** (1) App Store submissions need export-compliance declaration; absence of `ITSAppUsesNonExemptEncryption` requires manual answering each upload. (2) No `PrivacyInfo.xcprivacy` in the app bundle; required-reason APIs (UserDefaults, file timestamps, disk space, etc.) and third-party SDK privacy manifests need aggregation for App Store review. (3) Release configuration uses `Apple Development` identity and enables previews/development assets, which is wrong for distribution archives and may bundle preview assets. (4) `Config.xcconfig`’s bundle identifier does not match the target override and is easy to misuse during local signing. (5) `UIApplicationSupportsIndirectInputEvents = NO` disables pointer/trackpad indirect input on iPadOS (UX regression, not performance).
- **Expected size/perf impact:** Privacy manifest/export key are submission blockers/delays; previews/development assets can add bundle size in Release; no runtime perf gain from `UIApplicationSupportsIndirectInputEvents=NO`; hardened signing avoids ad-hoc/dev-signed release mistakes. Bundle ID inconsistency can cause install/update or keychain mismatch if the xcconfig is ever used instead of target settings.
- **Recommendation:** Add `ITSAppUsesNonExemptEncryption = false` (if only standard encryption is used) and a `PrivacyInfo.xcprivacy` covering the app’s required-reason APIs and third-party SDKs; set Release `CODE_SIGN_STYLE`/identity to distribution (or leave signing to `xcodebuild` archive/export with explicit distribution profile) and remove `ENABLE_PREVIEWS`/`DEVELOPMENT_ASSET_PATHS` from Release; align `Config.xcconfig` or remove the conflicting `PRODUCT_BUNDLE_IDENTIFIER`; enable indirect input events unless deliberately unsupported; validate the archived IPA’s `Info.plist`/code signature in CI.

### P2 — `native/usenet/android.gradle.kts` builds/downloads all four ABIs on every `preBuild`

- **Severity:** P2
- **File:line:** `native/usenet/android.gradle.kts:31-36` (`usenetAbis` includes x86/x86_64), `:37-43` (`buildUsenetFromSource`), `:51-58` (registers one task per ABI), `:149` (`tasks.named("preBuild") { dependsOn(usenetBuildTasks) }`); `androidApp/build.gradle.kts:97` (main source set jniLibs always includes generated Usenet), `androidApp/build.gradle.kts:232` applies script unconditionally.
- **Problem:** Every Android build (debug or release, any single-ABI task) depends on all four Usenet tasks: downloads four 11–12 MB prebuilt files (if absent) or cross-builds Go/C++ for four ABIs. This happens even when building only arm64 for debug or when the APK split excludes x86. The script has good integrity checks (SHA-256, GitHub release URL regex, pinned manifest), but the ABI fan-out is unnecessary for normal development and adds network dependency/failure modes (unless offline, where missing prebuilt fails).
- **Expected size/perf impact:** Clean build downloads ~47 MB and copies ~47 MB into intermediates; source builds run four CMake/Go builds (minutes), slowing CI/local iteration and increasing disk usage. x86/x86_64 Usenet copies may never be used by a device-targeted release split.
- **Recommendation:** Register tasks per requested ABI/ variant, or make `preBuild` depend only on the ABIs needed by the current variant/split; align `usenetAbis` with the ABI policy (drop x86 if dropped from splits); cache prebuilt artifacts in CI keyed by `manifest.json` hash; keep integrity checks and consider `-PbuildUsenetFromSource` only in a dedicated build job.

### P2 — Gradle/Kotlin daemon memory settings are very large and Android CI does not override them

- **Severity:** P2
- **File:line:** `gradle.properties:3` (`kotlin.daemon.jvmargs=-Xmx8192M`), `:4` (`kotlin.native.jvmArgs=-Xmx16384M`), `:8` (`org.gradle.jvmargs=-Xmx12288M ... -XX:MaxMetaspaceSize=2048m`), `:9-10` (configuration/build cache enabled); `.github/workflows/android-release.yml:167-176` sets no JVM overrides (unlike iOS workflow which sets `NUVIO_GRADLE_JVMARGS`/`NUVIO_KOTLIN_NATIVE_JVMARGS` at `ios-test-build.yml:31-35`).
- **Problem:** Default Gradle heap is 12 GB and Kotlin daemon 8 GB; on standard GitHub-hosted `ubuntu-latest` runners with ~7–16 GB total RAM, combined daemons can overcommit/OOM or trigger slow swapping. The iOS workflow explicitly overrides memory, but Android release/PR workflows do not. Also `kotlin.native.ignoreDisabledTargets` is not set, producing cross-compilation warnings on non-macOS hosts (observed in offline dependency run).
- **Expected size/perf impact:** Build reliability/flakiness rather than APK size; OOM kills or GC thrash can significantly slow CI. No user-facing perf impact.
- **Recommendation:** Set CI-appropriate `ORG_GRADLE_PROJECT_org.gradle.jvmargs`/`KOTLIN_DAEMON_JVMARGS` in Android workflows (like iOS), or lower defaults to e.g. Gradle 4–6 GB / Kotlin daemon 2–4 GB and increase only on high-memory build hosts; add `kotlin.native.ignoreDisabledTargets=true` if cross-platform config warnings are undesirable.

### P3 — 40 MB of custom AARs and a junk `test.yml` are committed; custom AARs lack metadata/POM

- **Severity:** P3
- **File:line:** `composeApp/libs/` (13 AARs, 40 MB total, largest `lib-nuvio-engine-android-0.1.8.aar` 16.5 MB, `lib-decoder-ffmpeg-release.aar` 9.2 MB, `nuvio-libass-release.aar` 5.5 MB); `composeApp/libs/test.yml` is a tracked 10-byte file containing `jdjdjdjd`; `androidApp/build.gradle.kts:232` applies `native/usenet/android.gradle.kts` unconditionally; `composeApp/build.gradle.kts:534` fileTree.
- **Problem:** Binary AARs are checked directly into Git with no POM/module metadata/version manifest; `test.yml` is accidental junk. AAR metadata exists (`minCompileSdk=35` for Media3 AARs, `minCompileSdk=36` for quickjs, `minCompileSdk=1` for nuvio-libass/engine) but versions/sources are opaque. Because the Media3 AARs lack POMs, dependencies such as Guava/RecyclerView/annotation must be manually mirrored in Gradle (see P2 finding), and local AARs can silently diverge from stock Media3 1.8.0 modules.
- **Expected size/perf impact:** Every clone/CI checkout transfers 40 MB of binaries; Git history grows permanently; stale AARs can keep old native payloads (e.g., 16.5 MB engine, 9.2 MB FFmpeg decoder) and defeat upgrades. No runtime impact from `test.yml`, but it is noise in artifact/release checks.
- **Recommendation:** Move custom AARs to an internal Maven repo/package registry (or Git LFS as an interim) with POM/consumer rules and checksums; add a `libs/README`/version manifest mapping AAR files to upstream versions; delete `test.yml`; add a CI check rejecting untracked/unexpected files in `composeApp/libs`.

### P3 — iOS builds depend on hardcoded sibling-repo paths and a mutable preparation script contract

- **Severity:** P3
- **File:line:** `composeApp/build.gradle.kts:264-265` (`rootProject.file("../nuvio-engine/platform/apple/NuvioEngine.xcframework")`, `rootProject.file("../nuvio-usenet-engine/build/ios/NuvioUsenet.xcframework")`), `scripts/prepare-ios-dependencies.sh:14-17` (supports `NUVIO_ENGINE_ROOT` env, but Gradle path is hardcoded `../nuvio-engine`), `:20` (`NUVIO_USENET_ENGINE_REPOSITORY` env supported in script, Gradle path hardcoded `../nuvio-usenet-engine`), `:36-47` (returns early if `Info.plist` exists without re-verifying cached content checksum), `.gitmodules` (`MPVKit` branch `Nuvio`).
- **Problem:** The iOS Gradle configuration assumes sibling checkouts at exact paths; users/CI who set the script’s env overrides (`NUVIO_ENGINE_ROOT`, `NUVIO_USENET_ENGINE_REPOSITORY`, custom `NUVIO_USENET_ENGINE_REPOSITORY`) will download to a path Gradle does not read. Cached framework directories skip checksum verification, so tampered/corrupt cached artifacts can be reused. The script is the only pin for Apple engine versions; Gradle source build uses hardcoded sibling paths.
- **Expected size/perf impact:** Build failures/reproducibility risk rather than APK size; bad cached frameworks can cause hard-to-debug linker/runtime failures; rebuild from scratch time.
- **Recommendation:** Pass engine paths through Gradle properties/environment shared with the script (single source of truth), fail fast with a clear message if missing, verify checksums even for cached directories (or use a versioned cache directory), and pin the `MPVKit` submodule commit in CI (submodule commit is already tracked; document/update procedure).

### P3 — Small build-configuration inconsistencies and hygiene

- **Severity:** P3
- **File:line / evidence:**
  - `androidApp/build.gradle.kts:176-181`: condition `buildType.startsWith("nonMinified") || buildType.startsWith("benchmark") && buildType != "benchmark"` — `&&` binds tighter than `||`, so the second arm is always false; the block is effectively only for `nonMinified*` variants. Dead/incorrect intent; clean up.
  - `androidApp/src/main/AndroidManifest.xml:93-201`: seven launcher activities (`AppIconDefault`, `AppIconArcticBlue`, `AppIconEmerald`, `AppIconRoseGold`, `AppIconCopper`, `AppIconGraphite`, `AppIconGold`) all exported with `MAIN/LAUNCHER` filters, six disabled. Using `<activity-alias>` can reduce duplicated activity/theme entries and launcher icon resource handling; also verify the alternate icon mipmaps are needed in every build (they are bundled in all variants).
  - `androidApp/build.gradle.kts:55-56` / `gradle/libs.versions.toml:6-7`: app/compose use `compileSdk = 37`, `compileSdkMinor = 1`; `baselineprofile/build.gradle.kts:8` uses `compileSdk = 37` without minor. No AGP compileSdk warning was emitted in the offline configuration run with AGP 9.2.0, but the minor-version API is AGP-9.2-specific and the two modules differ; align them and note the minimum AGP version.
  - `.github/workflows/android-release.yml:202-209`: release publishes only `full` flavor APKs; there is no `bundlePlaystoreRelease`/AAB job in the inspected workflows, and no `playstore` artifact path. If Play Store distribution is handled elsewhere, this is fine; otherwise the `playstore` flavor is untested/unshipped by CI.
  - `androidApp/build.gradle.kts:141-142` and `:156-157`: `isShrinkResources` is correctly enabled for release/benchmark (and `isMinifyEnabled` is true by default), but both are silently disabled if `-PreleaseMinifyEnabled=false`; ensure release CI asserts both remain enabled.
- **Problem:** Dead logic and duplicated config make future edits error-prone; alternate launcher icons and seven activities add manifest/resource overhead; compileSdk minor inconsistency can cause AAR metadata/consumption mismatches; release pipeline may not cover playstore distribution; resource shrinking can be accidentally disabled by a property.
- **Expected size/perf impact:** Small APK size overhead from duplicate launcher icons/activities; no correctness impact from the dead condition today; misconfigured `releaseMinifyEnabled` would materially increase APK size (DEX + resources) with no CI guard; missing playstore verification risks Play release regressions.
- **Recommendation:** Simplify the `onVariants` condition; consider activity aliases for alternate icons; align `compileSdk`/minor across modules and document AGP requirement; add a release CI assertion for `isMinifyEnabled`/`isShrinkResources` and a playstore build job/check if Play is shipped; confirm the release artifact flavor(s) expected by the store pipeline.

---

## 2. Native / AAR Size Inventory (measured)

### 2.1 Per-ABI merged native payload (`androidApp/build/intermediates/merged_native_libs/fullDebug/mergeFullDebugNativeLibs/out/lib`)

| ABI | Bytes | MiB | Notes |
|---|---:|---:|---|
| arm64-v8a | 109,303,848 | 104.2 | 24 `.so` files; onnx 22.2 MB, mpv 15.6, avcodec 12.5 |
| armeabi-v7a | 89,541,920 | 85.4 | 24 `.so` files |
| x86 | 117,534,608 | 112.1 | 24 `.so` files; x86 onnx 26.5 MB |
| x86_64 | 122,463,432 | 116.8 | 24 `.so` files; x86_64 avcodec 16.7 MB, onnx 25.6 MB |
| **Total** | **438,843,808** | **418.6** | Universal debug tree |

### 2.2 AAR contents (`unzip -l`)

| AAR / source | Archive size | Unzipped total | Largest native entries |
|---|---:|---:|---|
| `composeApp/libs/lib-nuvio-engine-android-0.1.8.aar` | 16,473,218 | 41,212,507 | `libnuvio_engine.so`: 11,585,008 x86_64 / 11,089,160 arm64 / 10,864,936 x86 / 7,571,612 armv7 |
| `composeApp/libs/nuvio-libass-release.aar` | 5,476,314 | 12,592,832 | `libasskt.so`: 3,269,528 x86 / 3,175,912 x86_64 / 3,101,848 arm64 / 2,888,000 armv7 |
| `composeApp/libs/lib-decoder-ffmpeg-release.aar` | 9,198,662 | 21,022,113 | `libffmpegJNI.so`: 5,800,476 x86 / 5,712,504 x86_64 / 4,765,104 arm64 / 4,730,120 armv7 |
| `composeApp/libs/lib-decoder-av1-release.aar` | 2,888,290 | 7,116,359 | `libgav1JNI.so`: 2,162,784 x86_64 / 1,687,936 x86 / 1,632,320 arm64 / 1,615,904 armv7 |
| `composeApp/libs/lib-decoder-mpegh-release.aar` | 1,353,272 | 3,273,197 | `libmpeghJNI.so`: 854,408 x86_64 / 843,800 x86 / 796,296 arm64 / 760,736 armv7 |
| `composeApp/libs/quickjs-kt-android-1.0.5-nuvio.aar` | 1,884,250 | 3,726,680 | `libquickjs.so`: 971,640 x86_64 / 962,008 arm64 / 935,256 x86 / 708,996 armv7 |
| `composeApp/libs/lib-exoplayer-release.aar` | 1,601,930 | 1,792,374 | 178 files; classes.jar 1,662,009; tiny `libmedia3_exoplayer_jni.so` 5–8 KB |
| `composeApp/libs/lib-common-release.aar` | 541,507 | 581,596 | classes.jar 562,748 |
| `composeApp/libs/lib-extractor-release.aar` | 807,138 | 873,510 | classes.jar 859,602 |
| `composeApp/libs/lib-ui-release.aar` | 432,116 | 742,389 | classes.jar 195,679; 41 RecyclerView refs |
| `composeApp/libs/lib-exoplayer-hls-release.aar` | 217,410 | 238,957 | classes.jar 227,769 |
| `composeApp/libs/lib-datasource-release.aar` | 177,480 | 192,121 | classes.jar 188,894 |
| `composeApp/libs/lib-datasource-okhttp-release.aar` | 10,391 | — | classes.jar 9,864 |
| `mpv-android-lib:0.2.2` (Gradle cache `lib.aar`) | — | 198,738,266 | `libmpv.so` 12.6–16.7 MB; `libavcodec.so` 12.0–16.7 MB; `libc++_shared.so` 7.6–9.5 MB; `libavfilter.so` 3.5–5.5 MB; `libavformat.so` 3.2–3.9 MB; `assets/subfont.ttf` 6,355,284 |
| `sherpa-onnx-1.13.8.aar` (`composeApp/build/audio-sync`) | 48 MB (approx) | 127,879,717 | `libonnxruntime.so` 15.4–26.5 MB per ABI; `libsherpa-onnx-jni.so` 3.4–5.4 MB; c-api/cxx excluded by packaging |
| Usenet generated prebuilts (`androidApp/build/generated/usenet/jniLibs`) | — | ~47 MB (4 × 11–12 MB) | arm64 11,490,688 / armv7 11,444,444 / x86 11,509,928 / x86_64 12,393,280 bytes |

- **Total tracked `composeApp/libs/*.aar`: 40 MB.**
- **Native/JNI symbols:** `keepDebugSymbols` on Usenet plus `debugSymbolLevel=FULL` means release APK native size can exceed these already-high numbers; measure a release build before publishing.

---

## 3. Dependency Resolution Evidence

Command run (offline, no source edits):

```
./gradlew :androidApp:dependencies --configuration fullReleaseRuntimeClasspath \
  --offline --console=plain --no-configuration-cache
```

Result: exit 0. Only warnings were Kotlin/Native disabled-target/cinterop warnings on Windows (`composeApp`), no AGP/compileSdk warning. Key resolved facts:

| Dependency | Declared / resolved | Verdict |
|---|---|---|
| OkHttp | `composeApp/build.gradle.kts:510` 4.12.0 → **5.3.2**; Ktor 3.4.1 → `okhttp-jvm:5.3.2`; test `mockwebserver:5.3.2` | Stale declaration, not a runtime duplicate; align/remove |
| `kotlin-reflect` | **2.3.10** via Supabase auth/cryptography chain; Kotlin 2.4.10 stdlib | Version skew; 1,033 reflect classes in baseline profile; constrain/exclude if possible |
| Ktor | catalog 3.4.1; resolved **13** `:3.4.0` modules (`content-negotiation`, `websockets`, `serialization-kotlinx*`) alongside 3.4.1 core/okhttp | Mixed patch versions; add constraints/BOM |
| `annotation-experimental` | 1.3.1 → **1.4.1** | Stale no-op pin |
| Guava | `guava:33.3.1-android` + `failureaccess`, `listenablefuture` (empty), `jsr305`, `checker-qual`, `error_prone_annotations`, `j2objc` | Required by local Media3 AARs (497/937/212/67/95 `com/google/common` refs); no duplicate Guava resolved. Do not remove without adding POM transitives |
| Gson | 2.11.0, **0 source refs**, 0 baseline rules | Unused; remove |
| Supabase | postgrest/auth/functions/storage/realtime all 3.4.1; source refs ~87/139/5/46/13 | All five modules used; no unused Supabase module found |
| Media3 | stock resolved: dash, smoothstreaming, rtsp, decoder, session, container, database, effect 1.8.0; stock common/exoplayer/hls/ui/datasource/datasource-okhttp/extractor excluded | Local AARs supply excluded modules; several declarations are dead; fragile hybrid |
| `material-icons-extended` | plugin accessor 1.7.3 → `material-icons-extended-android:1.7.6` (35 MB AAR); 352 refs / 144 distinct icons | Heavy; replace with core + selected icons |
| `recyclerview` | 1.4.0 direct; `lib-ui-release.aar` has 41 `androidx/recyclerview` refs | Required by local Media3 UI; keep |
| `sentry-android` | 8.47.0 incl. `sentry-android-ndk` + `sentry-android-replay`; native symbol upload disabled | See P2 Sentry finding |
| `compose-uiToolingPreview` | declared in both `androidMain` (`:503`) and `commonMain` (`:576`) | Duplicate harmless; clean up |
| `appcompat` | declared in both `androidApp` (`:216`) and `composeApp` (`:504`); used for `AppCompatDelegate`/`Theme.AppCompat` | Legitimate; duplicate declaration only |
| Test harness | `MdbListTestHarness` / `androidHostTest` / `mockwebserver` / Robolectric are test-only; `testFixtures` only `androidTest` assets | No production harness bloat found |

**Note on “harness”:** no production `harness` module/dependency exists. The only harness-like code is test-only (`com.nuvio.app.features.mdblist.MdbListTestHarness` under `commonTest`, `androidHostTest` infrastructure, and `androidApp/src/androidTest` sources). `testFixtures/` is wired only to `androidTest` assets (`androidApp/build.gradle.kts:93`). No action needed except keeping test dependencies out of release configurations (they are).

---

## 4. Baseline Profile Detail

- `androidApp/build.gradle.kts:100`: `sourceSets.getByName("main").baselineProfiles.directories.add("src/main/generated/baselineProfiles")`.
- `androidApp/build.gradle.kts:185-190`: `automaticGenerationDuringBuild=false`, `saveInSrc=true`, `mergeIntoMain=true`, `baselineProfileOutputDir="generated/baselineProfiles"`.
- `git show --stat 56abfaaa`: generated profile commit added 117,050 lines (62,631 + 54,419) across `baseline-prof.txt` and `startup-prof.txt`; generator/commit named `perf(android): add benchmark build and generated baseline profile`.
- `git log -- androidApp/src/main/baseline-prof.txt`: last touched `4b0ebd92`, `bb1a5ffa` (older than `56abfaaa`); generated dir has no later commit.
- `wc -l`: 11,375 / 62,630 / 54,418 lines. Raw bytes: 1,420,720 / 6,948,108 / 5,751,242 (14.1 MB total).
- `grep -c '^L'`: 62,630-line file has 12,745 class rules; 54,418-line startup file has 12,772 class rules (startup is not a subset).
- Overlap (`comm -12` on sorted lines): 52,760 lines shared; 97% of startup lines appear in baseline; 84% of baseline lines appear in startup.
- Package distribution in `baseline-prof.txt` top packages: `com.nuvio.app` 2,596; `nuvio.composeapp.generated` 1,847; `androidx.compose.ui` 1,340; `kotlin.reflect.jvm` 1,033; `androidx.compose.foundation` 534; `androidx.compose.runtime` 465; `androidx.compose.animation` 342; `io.ktor.client` 261; `io.sentry` 231; `io.github.jan` 184; `io.sentry.android` 169; `androidx.work.impl` 140; `kotlinx.coroutines.flow` 137; `kotlinx.coroutines` 132; `androidx.compose.material3` 131.
- `startup-prof.txt` counts: 1,847 generated resources; 620 Sentry; 490 Ktor; 263 OkHttp; 1,051 `kotlin.reflect`; 2,597 app classes.
- Generator behavior: `launchHome()` (`:57-62`) does `pressHome`, `startActivityAndWait`, waits up to 15 s for package, then `Thread.sleep(6000)` — so the startup collection includes home content loading/network/background work. `runJourney` (`:64-70`) catches all throwables and logs, so a failed UI journey does not fail the run or report a partial profile.
- `baselineprofile/build.gradle.kts:27`: `useConnectedDevices = true` means profile regeneration needs a real device and is not run in the inspected CI workflows.

**Recommendation summary for profiles:** remove `androidApp/src/main/baseline-prof.txt`; choose a single output/source directory; regenerate against current code with a short startup-only collection and separate journeys including player/library/search/download; enforce a profile size/rules budget and fail on journey failure; commit generated profiles only if required (otherwise CI-generated artifact), and use Git LFS if committed.

---

## 5. Manifest / Network / Security Detail

- `androidApp/src/main/AndroidManifest.xml:17`: `allowBackup="false"` (positive).
- `:20`: `largeHeap="true"` (P2).
- `:22`: `usesCleartextTraffic="true"` (P1).
- `:23`: `networkSecurityConfig="@xml/network_security_config"`.
- `composeApp/src/androidMain/res/xml/network_security_config.xml:3`: `cleartextTrafficPermitted="true"` on `base-config`; trust anchors `system` + `@raw/isrg_root_x1` + `@raw/isrg_root_x2` (no user CAs; positive). Note: because the config is present, on Android 7+ it overrides `usesCleartextTraffic`; both are set permissively.
- `androidApp/src/main/AndroidManifest.xml:35` etc.: `configChanges="screenSize|smallestScreenSize|screenLayout|orientation"`; no `uiMode|density|fontScale|locale`; config changes like dark mode/font scale/locale will recreate Activity (expected Android behavior; not necessarily a bug).
- `:93-201`: seven launcher activities for icon colorways; six `enabled="false"` (P3 bloat).
- `androidApp/src/benchmark/AndroidManifest.xml:4`: `<profileable android:shell="true" />` (positive for benchmark).
- Permissions: `INTERNET`, `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE`, `POST_NOTIFICATIONS`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_MEDIA_PLAYBACK` in main; `full` adds `REQUEST_INSTALL_PACKAGES`; `playstore` removes foreground-service permissions/services (`androidApp/src/playstore/AndroidManifest.xml:4-16`); compose `androidMain` adds `RUN_USER_INITIATED_JOBS`, `RECEIVE_BOOT_COMPLETED`, `FOREGROUND_SERVICE_DATA_SYNC`.
- No `RECORD_AUDIO`/microphone code found in app source or iOS Swift (`AudioRecord`/`AVAudioRecorder`/`recordPermission` searches returned none), so missing microphone usage descriptions are not currently a gap. `NSLocalNetworkUsageDescription` is present (`Info.plist:54`); no Bonjour/mDNS usage was evident in the inspected Swift/Info.plist.
- iOS `Info.plist:77-80`: `UIBackgroundModes = audio` only; `NSSupportsLiveActivities=true`; `UIApplicationSupportsIndirectInputEvents=false` (`Info.plist:83-84`, `project.pbxproj:549`).

---

## 6. Positive Verifications / Checked Items That Are Not Blockers

- `allowBackup="false"` (`androidApp/src/main/AndroidManifest.xml:17`).
- `isMinifyEnabled`/`isShrinkResources` are enabled by default for release and benchmark (`androidApp/build.gradle.kts:138-142`, `152-158`). Resource shrinking is present (not missing); only tied to the `releaseMinifyEnabled` property.
- `proguard-android-optimize.txt` is used with project rules (`androidApp/build.gradle.kts:143-146`); line numbers/source filenames are kept for crash reports (`proguard-rules.pro:4-5`).
- `packaging` excludes sherpa c-api/cxx duplicate API libs (`androidApp/build.gradle.kts:112`) and picks first copies of duplicated FFmpeg/STL libs (`:113-119`); no duplicate-native build failure is currently observed in `merged_native_libs`.
- `network_security_config` trust anchors do not include user CAs; only system + ISRG roots.
- Native downloads (sherpa AAR and Usenet prebuilts) are SHA-256 verified (`composeApp/build.gradle.kts:379-384`, `native/usenet/android.gradle.kts:82-133`); Usenet download URL is constrained to a GitHub release URL.
- `composeApp/build.gradle.kts:619-625` global Media3 excludes are intentional to substitute local AARs; not a missing dependency, but fragile as documented above.
- No AGP compileSdk warning was emitted by AGP 9.2.0 during offline configuration despite `compileSdk=37`/minor `1`; `baselineprofile` module compileSdk consistency is a P3 cleanup.
- `gradle.properties` enables configuration cache and build cache; `android.nonTransitiveRClass=true`, `android.useAndroidX=true`.
- `androidApp` release workflow sets `-Pnuvio.app.versionName` and artifact paths correctly for `assembleFullRelease` (`android-release.yml:202-209`); version name/code come from `iosApp/Configuration/Version.xcconfig` (`Version.xcconfig:1-2`, currently 166 / 1.1.0-beta.8).

---

## 7. Suggested Priority Order

1. **P1 native + packaging:** Turn off `debugSymbolLevel=FULL` for release (measure), revisit `keepDebugSymbols` for Usenet, and isolate/reduce `useLegacyPackaging=true`; get per-ABI release APK size numbers.
2. **P1 baseline profiles:** delete stale `src/main/baseline-prof.txt`, regenerate a short startup profile plus meaningful journeys, remove duplicate/stale generated artifacts, add size/staleness CI checks.
3. **P1 R8 rules:** shrink the broad `{ *; }` keep list for Supabase/Ktor/Media3/plugins/P2P/player/streams and verify release smoke tests.
4. **P1 security:** scope cleartext/ATS exceptions; remove global `usesCleartextTraffic`/`NSAllowsArbitraryLoads` or document an explicit user-controlled exception.
5. **P2 size/CI:** drop x86, restrict debug ABIs, make sherpa/Audio Sync optional, clean up Media3/AAR metadata, remove Gson, fix OkHttp/annotation/Ktor/kotlin-reflect drift, disable unused icons/sentry replay/ndk if not needed, and address iOS privacy/export/signing hardening.
6. **P3 hygiene:** remove `composeApp/libs/test.yml`, migrate AARs to Maven/LFS, align engine paths/compileSdk, clean dead `onVariants` condition, and document release flavor/AAB coverage.

---

## 8. Open Questions / Residual Risks

- No signed release APK/AAB was available, so exact release APK sizes (with `FULL` symbols and `useLegacyPackaging`) and final DEX size after R8 are not measured here; the 418.6 MiB native payload and AAR sizes are measured directly, but release symbol behavior must be verified with `assembleFullRelease`.
- Whether the `full`/`playstore` shipping process uses these APKs or an external AAB pipeline is not visible in the inspected workflows; `android-release.yml` builds only `full` APKs.
- Whether `libs.androidx.media3` stock modules (`dash`, `smoothstreaming`, `rtsp`, `decoder`, `session`, `container`, `database`, `effect`) are intentionally mixed with local AARs compiled from a different Media3 commit cannot be proven from AAR metadata alone; confirm versions/build provenance before upgrading.
- `useLegacyPackaging=true` may be genuinely required for executing the Usenet engine on Android 10+ (W^X); removing it without an alternative execution path would break Usenet. The recommendation is to isolate/measure and decide, not to blindly disable.
- Native crash symbolication depends on Sentry configuration/CI secrets not fully visible in the repo; verify whether `SENTRY_AUTH_TOKEN` is baked into the `NUVIO_LOCAL_PROPERTIES_BASE64` secret.

---

## 9. Three-Line Summary

1. Release size/install cost is dominated by 85–117 MiB of native libraries per ABI (418.6 MiB universal debug), compounded by `debugSymbolLevel=FULL`, `keepDebugSymbols`, and `useLegacyPackaging=true`.
2. Baseline profiles are 12.6 MB/117k lines with a stale duplicate `baseline-prof.txt`, a 97%-overlapping 12,772-class startup profile, and a hardcoded `com.nuviodebug.com` target that collides with debug; R8 keeps disable shrinking for Media3/Ktor/Supabase/plugins/player/streams.
3. Dependency/config hygiene: remove unused Gson, fix stale OkHttp/annotation pins and Ktor 3.4.0/kotlin-reflect 2.3.10 drift, shrink Material Icons/Audio Sync payloads, scope global cleartext/ATS, and close iOS privacy/export/signing gaps.

**Report path:** `C:\Users\ersi\.pi\agent\sessions\--C--Users-ersi--\subagent-artifacts\outputs\58b9200d-575e-4f37-90c5-76bfdcbeca6f\audit\build-deps-audit.md`
