# Android Home and Settings review

Home customization was buried under Layout, while catalog visibility, naming and ordering lived on a separate page. The old hint incorrectly suggested opening a row to reorder it.

- `AppShellComponents.kt`, `HomeScreen.kt`: reuse the Home settings route from a status-bar-safe tune button that scrolls away with the hero. With no hero slot, show a labeled action above the rows.
- `SettingsRootPage.kt`, `SettingsScreen.kt`, `SettingsFullScreenPages.kt`, `HomescreenSettingsPage.kt`: promote Customize Home and combine the summary, visibility controls, two-source picker, catalog/collection switches, rename, drag and reset. Keep the existing Catalogs route, sync and repository.
- `SettingsComponents.kt`, `SettingsSearch.kt`: charcoal card tokens, inset dividers, stronger labels, compact rows, coral headings/search treatment, visible rename affordance. Search retains Home Layout as a page term. Added English and Italian copy in `values{,-it}/strings.xml`.
- `SettingsPagesTest.kt`: covered the new root destination and combined picker/catalog controls.

**Validation:** `./gradlew.bat :androidApp:assembleFullDebug :composeApp:testAndroidHostTest --tests '*SettingsPagesTest' --tests '*ThemeAccessTest' --tests '*ThemeSettingsRepositoryTest' --tests '*HomeCatalogSettingsRepositoryTest'` passed (32 tests). `git diff --check` passed; nothing staged. On the Android emulator, opened Customize Home from the hero and Settings, expanded the picker and checked back navigation. Final search-title and semantics refinements were build/host-tested after the visual check.

**Remaining:** The emulator fixture had one catalog. Verify multi-addon drag, pinned collections, hero-off layout, Italian, large text and TalkBack on device. No backend, identity, version, dependency or iosApp changes.
