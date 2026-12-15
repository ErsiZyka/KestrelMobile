# Kestrel Cinematic UI — implementation plan

1. Theme: cinematic charcoal/coral Crimson palette, default theme CRIMSON, default NavBarStyle CLASSIC.
2. Bottom bar: solid dark classic bar with icon+label, animated coral indicator, no jelly/glow/haze by default.
3. Home hero: full-bleed billboard, double scrim, left-aligned logo/title/meta, white rectangular CTA,
   coral pager bars, remove backdrop-focus saliency analysis, 10 s auto-advance.
4. Cards/rows: compact bold row headers, transparent chevron, refined title/detail typography, GPU press scale.
5. Details hero: left-aligned header, top scrim, remove backdrop-focus saliency analysis, rectangular Play CTA,
   rounded-square action buttons.
6. Auth: rectangular 8dp fields/buttons.
7. Tests: update ThemeAccess tests, run full host suite, verify on emulator with fixture addon and screenshots,
   build release and publish update.
