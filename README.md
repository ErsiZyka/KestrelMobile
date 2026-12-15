# Kestrel

Kestrel is an independent, performance-focused Android fork of
[Nuvio Mobile](https://github.com/NuvioMedia/NuvioMobile), licensed under GPLv3.

- Bring your own sources (Stremio addons, media servers, local files): Kestrel turns them into a library with
  artwork, ratings, subtitles, watch progress and playback.
- No upstream Nuvio accounts, telemetry, update endpoint or web links are used by default. Hosted services are
  optional and configured locally (see [Docs/BRANDING.md](Docs/BRANDING.md)).
- This fork targets **Android**. The iOS wrapper is kept from upstream and is not part of the current rebrand.

## Build (Android)

Requires Android Studio / Android SDK 37.1 and JDK 17+.

```bash
./gradlew :androidApp:assembleFullDebug
./gradlew :androidApp:assembleFullRelease   # per-ABI APKs, R8 enabled
```

Optional local configuration (`local.properties`, gitignored): see [Docs/BRANDING.md](Docs/BRANDING.md).

## Performance audit

The baseline audit and benchmark results live in [`AUDIT.md`](AUDIT.md) and [`Docs/audit/`](Docs/audit/).

## License

[GNU General Public License v3.0](./LICENSE). Upstream copyright and attribution notices are preserved; see
Licenses & attributions in the app.
