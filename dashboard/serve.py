"""Serve the dashboard at http://localhost:8765/ (optional - index.html also works opened directly).

Usage:  python dashboard/serve.py [port]
"""
import functools
import http.server
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    """Static files with caching off, so a rebuilt data.js shows up on refresh."""

    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "application/javascript; charset=utf-8",
                      ".html": "text/html; charset=utf-8"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    handler = functools.partial(NoCacheHandler, directory=str(HERE))
    with http.server.ThreadingHTTPServer(("localhost", port), handler) as server:
        print(f"Serving {HERE} at http://localhost:{port}/  (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
