# -*- coding: utf-8 -*-
"""Serves in-memory HLS playlists to Kodi on 127.0.0.1 while the video plays."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import xbmc

_START_LIMIT = 60


def serve(files):
    """Serve {name: text} and return the base URL. Stops by itself when playback ends."""

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def do_GET(self):
            text = files.get(self.path.lstrip("/").split("?")[0])
            if text is None:
                self.send_error(404)
                return
            body = text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)
            self.server.last_request = time.time()

        do_HEAD = do_GET

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 0.5
    server.last_request = None
    threading.Thread(target=_run, args=(server,), name="a4kembeds-playlists", daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def _run(server):
    monitor, player = xbmc.Monitor(), xbmc.Player()
    created, played = time.time(), False
    try:
        while not monitor.abortRequested():
            server.handle_request()
            # Only after our first request: until then a previous video may still be playing.
            if server.last_request and player.isPlaying():
                played = True
            elif played or time.time() - (server.last_request or created) > _START_LIMIT:
                break
    finally:
        server.server_close()
