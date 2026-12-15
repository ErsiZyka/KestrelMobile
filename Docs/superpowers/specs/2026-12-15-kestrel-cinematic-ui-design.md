# Kestrel Cinematic UI — design (approved 2026-12-15)

## Intent
Make Kestrel feel like a modern cinematic streaming app (Netflix-like) without regressing the
performance work: charcoal surfaces, coral accent, full-bleed billboard hero, clean rows, solid bottom
bar, and GPU-only motion.

## Chosen approach (user-selected)
- Scope: **Cinematic core** — design tokens, Home billboard/rows/cards, bottom navigation, details hero,
  auth, and lightweight motion. Other screens inherit tokens.
- Palette: **Charcoal + Kestrel coral** — bg `#0B0B0F`, surface `#16161A`, card `#1F1F24`, text `#F5F5F7`,
  muted `#A0A0A8`, accent `#FF5A5F`. Implemented as the default `AppTheme.CRIMSON` palette.
- Navigation/motion: **Netflix bar + lightweight motion** — default `NavBarStyle.CLASSIC` restyled as a solid
  dark bar with animated coral indicator, labels and white active state; no jelly/glow/haze blur by default.
  Animations use `graphicsLayer` scale/alpha, short `animateFloatAsState`/spring; no per-frame layout work.

## Key changes
- Theme: recolor Crimson to cinematic charcoal/coral and make it default (fallback + picker order).
- Bottom bar: solid background, 1px hairline, equal items, icon+label, animated coral indicator.
- Home hero: full-bleed (no rounded bottom clip), top+bottom scrims, left-aligned logo/title/meta,
  white rectangular Details CTA, thin coral pager bars, remove saliency/backdrop focus analysis.
- Home rows/cards: cleaner bold row headers, compact title/detail typography, transparent chevron,
  subtle GPU press-scale (0.96) on poster cards via shared interaction source.
- Details hero: left-aligned title/meta, top+bottom scrims, remove backdrop focus analysis, rectangular
  8dp Play CTA and rounded-square action buttons.
- Auth: rectangular 8dp CTA/field shapes to match the cinematic language.
- Performance guardrails: no new dependencies, no blur/haze in default nav, no per-frame composition reads,
  keep MotionDurationScale respected via Compose animation APIs.

## Non-goals
- No content/feature changes, no new navigation structure, no iOS changes.
- Existing non-default themes and nav styles remain selectable.
