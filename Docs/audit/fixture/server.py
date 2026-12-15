#!/usr/bin/env python3
"""Local Stremio-compatible test addon + media fixture for Kestrel end-to-end checks and benchmarks.

Usage: python Docs/audit/fixture/server.py [port] [data_dir]
Generates deterministic posters/backdrops, a 30 s MP4 with 2 audio and 2 subtitle tracks, and serves
manifest/catalog/meta/stream endpoints on 0.0.0.0 so the Android emulator can reach it at 10.0.2.2.
Requests are appended to <data_dir>/requests.log.
"""
from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
DATA = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path(os.environ.get("TEMP", "/tmp")) / "kestrel-fixture"
HOST = "10.0.2.2"
BASE = f"http://{HOST}:{PORT}"
ITEMS = 60
PAGE = 20
LOG_LOCK = threading.Lock()


def gen_assets():
    from PIL import Image, ImageDraw
    (DATA / "posters").mkdir(parents=True, exist_ok=True)
    (DATA / "backdrops").mkdir(parents=True, exist_ok=True)
    (DATA / "media").mkdir(parents=True, exist_ok=True)
    (DATA / "subs").mkdir(parents=True, exist_ok=True)
    palettes = [((11, 12, 14), (255, 90, 95)), ((10, 20, 30), (56, 189, 248)), ((10, 28, 22), (52, 211, 153)),
                ((28, 18, 12), (245, 196, 81)), ((22, 12, 24), (192, 132, 252)), ((26, 14, 18), (244, 114, 182))]
    for i in range(12):
        bg, accent = palettes[i % len(palettes)]
        for kind, size in (("posters", (400, 600)), ("backdrops", (1280, 720))):
            path = DATA / kind / f"{i}.jpg"
            if path.exists():
                continue
            im = Image.new("RGB", size, bg)
            d = ImageDraw.Draw(im)
            w, h = size
            for y in range(h):
                t = y / max(1, h - 1)
                col = tuple(int(bg[c] + (accent[c] - bg[c]) * (0.35 * (1 - t))) for c in range(3))
                d.line([(0, y), (w, y)], fill=col)
            d.ellipse((w * 0.55, h * 0.1, w * 1.1, h * 0.75), fill=tuple(int(c * 0.6) for c in accent))
            d.rectangle((w * 0.08, h * 0.68, w * 0.4, h * 0.78), fill=accent)
            d.text((w * 0.1, h * 0.12), f"KESTREL {kind[:-1].upper()} {i}", fill=(244, 244, 245))
            im.save(path, quality=78)
    for name, content in {
        "en.srt": "1\n00:00:00,500 --> 00:00:04,500\nKestrel local test subtitle (English)\n\n2\n00:00:05,000 --> 00:00:09,500\nSecond cue on the local fixture\n\n3\n00:00:10,000 --> 00:00:29,000\nPlayback, audio tracks and subtitles work\n",
        "it.srt": "1\n00:00:00,500 --> 00:00:04,500\nSottotitolo di test locale (Italiano)\n\n2\n00:00:05,000 --> 00:00:09,500\nSeconda battuta del fixture locale\n\n3\n00:00:10,000 --> 00:00:29,000\nRiproduzione, tracce audio e sottotitoli funzionano\n",
        "en.ass": "[Script Info]\nScriptType: v4.00+\nPlayResX: 640\nPlayResY: 360\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,28,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:00.50,0:00:09.00,Default,,0,0,0,,Local ASS subtitle - Kestrel\\NSecond line\nDialogue: 0,0:00:10.00,0:00:29.00,Default,,0,0,0,,ASS styling active\n",
    }.items():
        (DATA / "subs" / name).write_text(content, encoding="utf-8")
    video = DATA / "media" / "test.mp4"
    if not video.exists():
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=30",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=30",
            "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=30",
            "-i", str(DATA / "subs" / "en.srt"), "-i", str(DATA / "subs" / "it.srt"),
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s", "-map", "4:s",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-profile:v", "baseline", "-g", "48",
            "-c:a", "aac", "-b:a", "96k", "-c:s", "mov_text", "-t", "30",
            "-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=English",
            "-metadata:s:a:1", "language=ita", "-metadata:s:a:1", "title=Italiano",
            "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=English",
            "-metadata:s:s:1", "language=ita", "-metadata:s:s:1", "title=Italiano",
            str(video),
        ]
        subprocess.run(cmd, check=True)


def manifest():
    return {
        "id": "org.kestrel.localtest",
        "version": "1.0.0",
        "name": "Kestrel Local Test",
        "description": "Deterministic local addon for Kestrel benchmarks and E2E tests",
        "logo": f"{BASE}/posters/0.jpg",
        "resources": ["catalog", "meta", "stream"],
        "types": ["movie"],
        "catalogs": [{"type": "movie", "id": "kestrel_local", "name": "Kestrel Local"}],
        "idPrefixes": ["kst"],
        "behaviorHints": {"configurable": False},
    }


def meta_item(i: int):
    return {
        "id": f"kst:{i}", "type": "movie",
        "name": f"Kestrel Test Movie {i:02d}",
        "poster": f"{BASE}/posters/{i % 12}.jpg",
        "background": f"{BASE}/backdrops/{i % 12}.jpg",
        "posterShape": "poster",
        "releaseInfo": f"{2020 + (i % 6)}",
        "imdbRating": f"{6.5 + (i % 5) * 0.5:.1f}",
        "description": "Local fixture movie for testing catalogs, details and playback.",
        "runtime": "30 min",
    }


def catalog(skip: int):
    start = skip or 0
    items = [meta_item(i) for i in range(start + 1, min(ITEMS, start + PAGE) + 1)]
    return {"metas": items, "hasMore": start + PAGE < ITEMS}


def stream(i: int):
    return {"streams": [{
        "name": "Local",
        "title": f"Local Test · H.264 + 2 audio + 2 subs ({i})",
        "url": f"{BASE}/media/test.mp4",
        "behaviorHints": {"filename": "test.mp4"},
        "subtitles": [
            {"id": "en", "url": f"{BASE}/subs/en.srt", "lang": "eng"},
            {"id": "it", "url": f"{BASE}/subs/it.srt", "lang": "ita"},
            {"id": "en-ass", "url": f"{BASE}/subs/en.ass", "lang": "eng"},
        ],
    }]}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        pass

    def _log(self):
        with LOG_LOCK:
            with (DATA / "requests.log").open("a", encoding="utf-8") as fh:
                fh.write(f"{time.time():.3f} {self.path}\n")

    def _send_json(self, obj, cache: str = "no-store"):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, cache: str = "public, max-age=86400"):
        if not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", cache)
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(64 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def do_GET(self):
        self._log()
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path.endswith("/manifest.json") or path == "/manifest.json":
                self._send_json(manifest(), "public, max-age=60")
            elif path.startswith("/catalog/movie/kestrel_local"):
                tail = path.rsplit("/", 1)[-1]
                skip = 0
                if "skip=" in tail:
                    try:
                        skip = int(tail.split("skip=")[1].removesuffix(".json"))
                    except ValueError:
                        skip = 0
                self._send_json(catalog(skip), "public, max-age=30")
            elif path.startswith("/meta/movie/"):
                ident = path.rsplit("/", 1)[-1].removesuffix(".json")
                try:
                    i = int(ident.split(":")[-1])
                except ValueError:
                    i = 1
                meta = {**meta_item(i), "videos": []}
                self._send_json(meta)
            elif path.startswith("/stream/movie/"):
                ident = path.rsplit("/", 1)[-1].removesuffix(".json")
                try:
                    i = int(ident.split(":")[-1])
                except ValueError:
                    i = 1
                self._send_json(stream(i))
            elif path.startswith("/posters/"):
                self._send_file(DATA / "posters" / Path(path).name)
            elif path.startswith("/backdrops/"):
                self._send_file(DATA / "backdrops" / Path(path).name)
            elif path.startswith("/subs/"):
                self._send_file(DATA / "subs" / Path(path).name, "no-store")
            elif path == "/media/test.mp4":
                self._send_file(DATA / "media" / "test.mp4")
            else:
                self.send_error(404)
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    gen_assets()
    (DATA / "requests.log").write_text("", encoding="utf-8")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Fixture ready at {BASE} (data: {DATA})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
