#!/usr/bin/env bash
# Scripted Android emulator benchmark for the Kestrel/Nuvio fork.
# Usage: bench.sh <package> <activity-component> <label> [fixture_port]
# Requires: adb on PATH, fixture server running (Docs/audit/fixture/server.py), rooted emulator if package is release.
set -euo pipefail
PKG="${1:?package}"; ACT="${2:?activity}"; LABEL="${3:?label}"; PORT="${4:-8099}"
ADB="${ADB:-adb}"
LOG="${FIXTURE_LOG:-$LOCALAPPDATA/Temp/kestrel-fixture/requests.log}"
OUT="Docs/audit/bench-${LABEL}.md"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

median() { sort -n "$1" | awk '{a[NR]=$1} END{if(NR==0)print 0; else if(NR%2)print a[(NR+1)/2]; else print (a[NR/2]+a[NR/2+1])/2}'; }
pkg_pid() { $ADB shell pidof "$PKG" 2>/dev/null | tr -d '\r' | head -1; }
cpu_jiffies() {
  local pid; pid="$(pkg_pid)"
  [ -n "$pid" ] || { echo 0; return; }
  $ADB shell "cat /proc/$pid/stat 2>/dev/null" | tr -d '\r' | awk '{print $14+$15}'
}
pss_kb() {
  $ADB shell "dumpsys meminfo $PKG" | tr -d '\r' | awk '/TOTAL PSS:/{print $3; exit}'
}

wait_home() {
  # Give catalog + hero meta + first images time to settle.
  sleep "${1:-7}"
}

echo "Benchmark $LABEL ($PKG / $ACT)" 
$ADB shell am force-stop "$PKG" >/dev/null 2>&1 || true

# ---- Cold startup x3 ----
: > "$TMP/cold"
for i in 1 2 3; do
  $ADB shell am force-stop "$PKG"
  sleep 1
  t=$($ADB shell am start -W -S -n "$ACT" 2>&1 | tr -d '\r' | awk '/TotalTime:/{print $2}')
  echo "${t:-0}" >> "$TMP/cold"
  sleep 2
done
COLD_MED=$(median "$TMP/cold"); COLD_ALL=$(paste -sd/ "$TMP/cold")

wait_home 7
gc_now() { local pid; pid="$(pkg_pid)"; [ -n "$pid" ] && $ADB shell "kill -10 $pid" >/dev/null 2>&1 || true; sleep 1; }
gc_now
PSS_HOME=$(pss_kb)

# ---- Scripted UI flow: scroll home, open details, back, tabs, open catalog ----
$ADB shell dumpsys gfxinfo "$PKG" reset >/dev/null 2>&1 || true
: > "$LOG" 2>/dev/null || true
CPU_BEFORE=$(cpu_jiffies)
# vertical scrolls
for i in 1 2 3 4; do $ADB shell input swipe 540 1800 540 700 250; sleep 1; done
for i in 1 2 3 4; do $ADB shell input swipe 540 700 540 1800 250; sleep 1; done
# horizontal catalog row swipe
$ADB shell input swipe 950 1600 150 1600 250; sleep 1
# open first poster/details via hero "View Details" (tap center of button)
$ADB shell input tap 540 1120; sleep 4
$ADB shell input swipe 540 1800 540 700 300; sleep 1
$ADB shell input swipe 540 700 540 1800 300; sleep 1
$ADB shell input keyevent 4; sleep 2
# tabs
for x in 432 660 876 168; do $ADB shell input tap "$x" 2256; sleep 2; done
CPU_AFTER=$(cpu_jiffies)
sleep 1
gc_now
PSS_AFTER=$(pss_kb)
$ADB shell dumpsys gfxinfo "$PKG" > "$TMP/gfx" 2>/dev/null || true
REQ_TOTAL=$(wc -l < "$LOG" 2>/dev/null | tr -d ' ' || echo 0)
REQ_CATALOG=$(grep -c "/catalog/" "$LOG" 2>/dev/null || true)
REQ_MANIFEST=$(grep -c "/manifest.json" "$LOG" 2>/dev/null || true)
REQ_META=$(grep -c "/meta/" "$LOG" 2>/dev/null || true)
CPU_MS=$(( (CPU_AFTER - CPU_BEFORE) * 10 ))
frames=$(awk '/Total frames rendered:/{print $4; exit}' "$TMP/gfx")
janky=$(awk '/Janky frames:/{gsub(/[()]/,""); print $3; exit}' "$TMP/gfx")
p50=$(awk '/50th percentile:/{print $3; exit}' "$TMP/gfx")
p90=$(awk '/90th percentile:/{print $3; exit}' "$TMP/gfx")
p99=$(awk '/99th percentile:/{print $3; exit}' "$TMP/gfx")
missed=$(awk '/Number Missed Vsync:/{print $4; exit}' "$TMP/gfx")

cat > "$OUT" <<EOF
# Benchmark — $LABEL

- Package: \`$PKG\`
- Activity: \`$ACT\`
- Device: Android emulator API 36 x86_64 (1080x2400 @420dpi, 6 GB RAM, 4 cores, host GPU)
- Fixture: local Stremio addon with 60 movies + 30 s MP4 (2 audio, 2 embedded subtitles)

| Metric | Value |
|---|---:|
| Cold start median (3 runs) | ${COLD_MED} ms |
| Cold start runs | ${COLD_ALL} ms |
| PSS after Home settle | ${PSS_HOME} KB |
| PSS after scripted flow | ${PSS_AFTER} KB |
| App CPU during flow (~26 s) | ${CPU_MS} ms |
| Frames rendered (gfxinfo) | ${frames:-n/a} |
| Janky frames | ${janky:-n/a} |
| Frame p50 / p90 / p99 | ${p50:-n/a} / ${p90:-n/a} / ${p99:-n/a} ms |
| Missed vsync | ${missed:-n/a} |
| Addon requests during flow | ${REQ_TOTAL} total / ${REQ_CATALOG} catalog / ${REQ_MANIFEST} manifest / ${REQ_META} meta |
EOF
cat "$OUT"
