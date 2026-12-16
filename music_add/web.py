"""Loopback-only web server for the music workshop."""

import errno
import json
import re
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from . import storage
from .library import library_genres
from .music import scan_library
from .web_jobs import Jobs, library_artists


def library_options():
    lib = storage.library()
    if not lib.get("scanned_at"):
        lib = scan_library()
    return {"playlists": lib["playlists"], "genres": library_genres(lib), "artists": library_artists(lib)}


STATIC = Path(__file__).with_name("static")
MAX_UPLOAD = 150 * 1024 * 1024


class MusicServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, jobs=None):
        self.token = secrets.token_urlsafe(32)
        super().__init__(address, Handler)
        self.jobs = jobs or Jobs()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def valid_host(self):
        return self.headers.get("Host") in (
            "127.0.0.1:" + str(self.server.server_port),
            "localhost:" + str(self.server.server_port),
        )

    def authenticated(self, media=False):
        token = (
            parse_qs(urlparse(self.path).query).get("token", [""])[0]
            if media
            else self.headers.get("X-Music-Token", "")
        )
        return secrets.compare_digest(token, self.server.token)

    def headers_for(self, code, mime, length, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: https://i.ytimg.com; media-src 'self' blob:; connect-src 'self'; frame-src https://www.youtube.com; frame-ancestors 'none'",
        )
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def json(self, code, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.headers_for(code, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def do_GET(self):
        if not self.valid_host():
            self.json(403, {"error": "Use the localhost address printed by music-add."})
            return
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/jobs/"):
                if not self.authenticated():
                    self.json(403, {"error": "Reload this page to reconnect."})
                    return
                self.json(200, self.server.jobs.snapshot(path.rsplit("/", 1)[1]))
            elif path.startswith("/media/"):
                if not self.authenticated(media=True):
                    self.json(403, {"error": "Audio session expired. Reload the page."})
                    return
                _, _, job_id, filename = path.split("/")
                self.send_audio(
                    self.server.jobs.media(job_id, filename), filename == "final.mp3"
                )
            elif path in ("/", "/app.js", "/app.css", "/melee-background.js", "/melee-assets/menu-music.m4a", "/melee-assets/menu.dat", "/melee-assets/ring.png", "/melee-assets/menu-lettering.ttf", "/melee-assets/sis-lettering.ttf", "/melee-assets/frame.png", "/melee-assets/character-tray.png", "/melee-assets/stage-light.png", "/melee-assets/stage-frame.png", "/melee-assets/stage-tile.png"):
                name = "index.html" if path == "/" else path[1:]
                body = (STATIC / name).read_bytes()
                if path == "/":
                    body = body.replace(b"__MUSIC_TOKEN__", self.server.token.encode())
                mime = {
                    "index.html": "text/html; charset=utf-8",
                    "app.js": "text/javascript; charset=utf-8",
                    "app.css": "text/css; charset=utf-8",
                    "melee-background.js": "text/javascript; charset=utf-8",
                    "melee-assets/menu.dat": "application/octet-stream",
                    "melee-assets/menu-music.m4a": "audio/mp4",
                    "melee-assets/ring.png": "image/png",
                    "melee-assets/menu-lettering.ttf": "font/ttf",
                    "melee-assets/sis-lettering.ttf": "font/ttf",
                    "melee-assets/frame.png": "image/png",
                    "melee-assets/character-tray.png": "image/png",
                    "melee-assets/stage-light.png": "image/png",
                    "melee-assets/stage-frame.png": "image/png",
                    "melee-assets/stage-tile.png": "image/png",

                }[name]
                self.headers_for(200, mime, len(body))
                self.wfile.write(body)
            else:
                self.json(404, {"error": "Not found"})
        except (KeyError, FileNotFoundError, ValueError):
            self.json(404, {"error": "Session or audio not found. Start a new song."})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_audio(self, path, download):
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        byte_range = self.headers.get("Range")
        if byte_range:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", byte_range)
            if not match or not any(match.groups()):
                self.headers_for(
                    416, "text/plain", 0, {"Content-Range": f"bytes */{size}"}
                )
                return
            left, right = match.groups()
            if left:
                start, end = int(left), min(int(right), size - 1) if right else size - 1
            else:
                start = max(0, size - int(right))
            if start > end or start >= size:
                self.headers_for(
                    416, "text/plain", 0, {"Content-Range": f"bytes */{size}"}
                )
                return
            status = 206
        extra = {"Accept-Ranges": "bytes"}
        if status == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        if download:
            extra["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(
                path.name
            )
        self.headers_for(status, "audio/mpeg", end - start + 1, extra)
        with path.open("rb") as audio:
            audio.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = audio.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_POST(self):
        if not self.valid_host() or not self.authenticated():
            self.json(403, {"error": "Reload this localhost page to reconnect."})
            return
        origin = self.headers.get("Origin")
        if origin and origin not in (
            "http://127.0.0.1:" + str(self.server.server_port),
            "http://localhost:" + str(self.server.server_port),
        ):
            self.json(403, {"error": "Request must come from this local app."})
            return
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > (MAX_UPLOAD if path == "/api/upload" else 65536):
                self.json(413, {"error": "File is too large (maximum 150 MB)."})
                return
            body = self.rfile.read(length)
            data = {} if path == "/api/upload" else json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise ValueError("Expected a request object.")
            if path == "/api/lookup":
                mode = data.get("mode", "url")
                if mode not in ("url", "youtube"):
                    raise ValueError("Choose YouTube search or a video URL.")
                query = str(data.get("query", ""))
                job = (self.server.jobs.search_youtube(query) if mode == "youtube"
                       else self.server.jobs.lookup(query))
            elif path == "/api/prepare":
                job = self.server.jobs.prepare(data.get("lookup_id"), data["video_id"])
            elif path == "/api/upload":
                filename = parse_qs(urlparse(self.path).query).get(
                    "name", ["audio.mp3"]
                )[0]
                job = self.server.jobs.upload(filename, body)
            elif path == "/api/render":
                job = self.server.jobs.render(data["prepare_id"], data)
            elif path == "/api/recommendations":
                focus = data.get("focus")
                if focus is not None and not isinstance(focus, dict):
                    raise ValueError("Expected song details.")
                spotify = data.get("spotify", [])
                if not isinstance(spotify, list) or len(spotify) > 2 or any(
                    not isinstance(url, str) or len(url) > 512 for url in spotify
                ):
                    raise ValueError("Enter up to two Spotify playlist links.")
                job = self.server.jobs.recommendations(focus, data.get("rotation", 0), spotify)
            elif path == "/api/library":
                job = self.server.jobs.submit("library", lambda _: library_options())
            else:
                self.json(404, {"error": "Not found"})
                return
            self.json(202, job)
        except (ValueError, TypeError, KeyError) as error:
            self.json(400, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass


def bind_server(port):
    """Use the preferred port, or let the OS reserve a free one if occupied."""
    try:
        return MusicServer(("127.0.0.1", port))
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        return MusicServer(("127.0.0.1", 0))


def serve(port=8765, open_browser=True):
    server = bind_server(port)
    url = "http://127.0.0.1:" + str(server.server_port)
    print(f"Music Add is ready: {url}\nPress Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.3, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Music Add…")
    finally:
        server.server_close()
        server.jobs.close()
