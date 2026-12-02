"""Serve the dashboard at http://localhost:8765/, with the database data/f1.db as /f1.db.

The page needs a server: browsers won't let a page opened as a file fetch f1.db.

Usage:  python dashboard/serve.py [port]
"""
import functools
import http.server
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE.parent / "data" / "f1.db"


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    """Static files with caching off, so an updated f1.db shows up on refresh."""

    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".js": "application/javascript; charset=utf-8",
                      ".html": "text/html; charset=utf-8"}

    def translate_path(self, path):
        if path.split("?", 1)[0] == "/f1.db":
            return str(DB)
        return super().translate_path(path)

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
