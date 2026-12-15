# Kestrel cinematic Android review

Reviewed all four supplied screenshots and the redesign diff. Locations below refer to edited sources.

| Severity | Location | Finding and fix |
|---|---|---|
| Medium | HomeHeroSection.kt:220 | Both home captures show a tinted band ending abruptly through the first shelf heading. Clipped scaled/parallax artwork to the stretched hero container. |
| Medium | AuthScreen.kt:120 | Muted placeholders and local-storage notice were below 4.5:1 on the captured dark surfaces. Changed #6E7178 to #91969E; retained field/button shapes. |
| Medium | HomeHeroSection.kt:384–402 | Clickable pager marks had no accessible name or selection state. Added title and current-page semantics; raised inactive opacity from 30% to 40%. |
| Low | NavigationBar.kt:478 | Unlabelled classic tabs measured 44dp high. Enforced a 48dp minimum inside the selectable area; labelled layout unchanged. |
| Low | ShelfComponents.kt:171; HomeHeroSection.kt:214 | Combined poster clipping and spring scaling in one graphics layer; removed 1% alpha compositing from the empty pager. Kept lift capture and click/long-press paths. |

Home title, metadata, CTA and pager align; the active nav marker and labels are distinct. Details Play/overflow controls align and the title clears the bottom fade. Auth primary and secondary actions have consistent corners and clear hierarchy. No changes to theme selection, backend, branding or app identity.

**Validation:** `./gradlew.bat :androidApp:assembleFullDebug` passed (1m54s); `git diff --check` passed; nothing staged. No new tests or post-edit captures. GPU/frame timing not measured.

**Remaining:** ShelfComponents.kt:279 truncates distinguishing title suffixes. HomeHeroSection.kt:405–406 pager marks remain closely spaced despite expanded Compose hit areas. Verify taps, TalkBack, large text, bright artwork and overscroll on device; profile scrolling and poster transitions before claiming performance gains.
