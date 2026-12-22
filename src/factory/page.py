"""The status page's server: one page and the JSON it draws, to this machine only.

It listens on the loopback address and has nothing that changes anything. A site open in
the same browser could still point a name of its own at that address and read the answer,
so a request is served only under a name that is this machine's.
"""

from __future__ import annotations

import ipaddress
import json
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import urlsplit

from factory.status import Status

HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                               "script-src 'unsafe-inline'; connect-src 'self'; img-src data:; "
                               "base-uri 'none'; form-action 'none'",
}


def allowed(host: str | None, names: tuple[str, ...] = ()) -> bool:
    """Whether a request's Host header names this machine: an address, `localhost`, or
    one of `names`. An address cannot be pointed elsewhere, so any is safe."""
    try:
        name = (urlsplit(f"//{host}").hostname or "").rstrip(".")
    except ValueError:
        return False
    if name == "localhost" or name.endswith(".localhost") or name in {n.lower() for n in names}:
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def serve(status: Status, port: int, names: tuple[str, ...] = ()) -> ThreadingHTTPServer:
    """The server, listening and not yet answering. Port 0 takes a free one."""
    page = resources.files("factory").joinpath("page.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if not allowed(self.headers.get("Host"), names):
                self.answer(403, "text/plain", b"Not a name of this machine; see --allow-host.\n")
                return
            path = urlsplit(self.path).path
            if path == "/":
                self.answer(200, "text/html; charset=utf-8", page)
            elif path == "/state.json":
                try:
                    body = json.dumps(status.snapshot()).encode()
                except Exception:  # the page keeps what it had and says the news is old
                    traceback.print_exc(file=sys.stderr)
                    self.answer(500, "text/plain", b"The state could not be read.\n")
                    return
                self.answer(200, "application/json", body)
            else:
                self.answer(404, "text/plain", b"Not found.\n")

        def answer(self, code: int, kind: str, body: bytes) -> None:
            self.send_response(code)
            for name, value in {**HEADERS, "Content-Type": kind,
                                "Content-Length": str(len(body))}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args) -> None:
            pass  # a page that asks every two seconds would fill the journal

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
