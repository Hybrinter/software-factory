"""Create and install the factory's two GitHub Apps with the manifest flow.

Run inside WSL:  python3 ops/phase0/create_apps.py --owner Hybrinter --repo software-factory
Then open http://localhost:8765/ in a browser signed in as the repository owner.

For each App the owner clicks "Create" (GitHub shows the permissions and asks for
confirmation) and then "Install" (choose only the one repository). The private keys
are written to ~/.config/software-factory/apps/ with mode 0600 and are never printed.
The script exits when both Apps are created and installed.

Permissions follow docs/council/design.md section 2.6.3. Neither App has
`workflows` or `administration`; only the gate App has `checks` and `statuses`.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ghapp import APPS_DIR, App, call

PORT = 8765
BASE = f"http://localhost:{PORT}"

APPS = {
    "agent": {
        "title": "factory-agent",
        "purpose": "Used by the daemon to push agent commits and open PRs and issues.",
        "permissions": {"contents": "write", "pull_requests": "write", "issues": "write"},
    },
    "gate": {
        "title": "factory-gate",
        "purpose": "Used by the gate to report factory/gate and merge green PRs.",
        "permissions": {
            "checks": "write",
            "statuses": "write",
            "contents": "write",
            "pull_requests": "write",
        },
    },
}


def manifest(key: str, owner: str, repo: str) -> dict:
    return {
        "name": f"{owner.lower()}-factory-{key}",
        "url": f"https://github.com/{owner}/{repo}",
        "description": APPS[key]["purpose"],
        # The factory polls; it receives no webhooks.
        "hook_attributes": {"url": "https://example.com/unused", "active": False},
        "redirect_url": f"{BASE}/callback",
        "public": False,
        "default_permissions": APPS[key]["permissions"],
        "default_events": [],
    }


class State:
    def __init__(self, owner: str, repo: str) -> None:
        self.owner, self.repo = owner, repo
        self.tokens = {key: secrets.token_urlsafe(16) for key in APPS}
        self.errors: list[str] = []

    def app_status(self, key: str) -> str:
        app = App(key)
        if not app.exists:
            return "missing"
        return "installed" if app.record.get("installation_id") else "created"

    @property
    def done(self) -> bool:
        return all(self.app_status(key) == "installed" for key in APPS)


def page(state: State) -> str:
    rows = []
    for key, spec in APPS.items():
        status = state.app_status(key)
        perms = ", ".join(f"{k}: {v}" for k, v in spec["permissions"].items())
        if status == "missing":
            body = json.dumps(manifest(key, state.owner, state.repo))
            action = (
                f'<form method="post" action="https://github.com/settings/apps/new?state='
                f'{state.tokens[key]}"><input type="hidden" name="manifest" '
                f'value="{html.escape(body, quote=True)}"><button>1. Create {spec["title"]}</button></form>'
            )
        elif status == "created":
            link = f'{App(key).record["html_url"]}/installations/new'
            action = (
                f'<a class="btn" href="{link}" target="_blank">2. Install on {state.repo} only</a>'
                f"<p>Choose <b>Only select repositories</b> and pick <b>{state.repo}</b>. "
                "This page updates by itself afterwards.</p>"
            )
        else:
            action = "<p class='ok'>Created and installed.</p>"
        rows.append(
            f"<section><h2>{spec['title']}</h2><p>{spec['purpose']}</p>"
            f"<p><small>Permissions: {perms}</small></p>{action}</section>"
        )
    errors = "".join(f"<p class='err'>{html.escape(e)}</p>" for e in state.errors)
    done = "<h2 class='ok'>Both Apps are ready. You can close this tab.</h2>" if state.done else ""
    waiting = any(state.app_status(key) == "created" for key in APPS)
    refresh = '<meta http-equiv="refresh" content="4">' if waiting and not state.done else ""
    return f"""<!doctype html><html><head><meta charset="utf-8">{refresh}
<title>Factory GitHub Apps</title><style>
body{{font:16px system-ui;max-width:640px;margin:40px auto;padding:0 16px}}
section{{border:1px solid #8884;border-radius:8px;padding:8px 16px;margin:16px 0}}
button,.btn{{font:inherit;padding:8px 14px;border-radius:6px;border:1px solid #888;
background:#1f6feb;color:#fff;text-decoration:none;display:inline-block;cursor:pointer}}
.ok{{color:#1a7f37}}.err{{color:#cf222e}}</style></head><body>
<h1>Factory GitHub Apps</h1>
<p>Repository: <b>{state.owner}/{state.repo}</b>. Do both steps for both Apps.</p>
{errors}{''.join(rows)}{done}</body></html>"""


def make_handler(state: State):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:  # keep the query string (the code) out of logs
            pass

        def _send(self, status: int, body: str, location: str | None = None) -> None:
            data = body.encode()
            self.send_response(status)
            if location:
                self.send_header("Location", location)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            url = urllib.parse.urlparse(self.path)
            if url.path == "/callback":
                query = urllib.parse.parse_qs(url.query)
                code = query.get("code", [""])[0]
                token = query.get("state", [""])[0]
                key = next((k for k, v in state.tokens.items() if v == token), None)
                if not key or not code:
                    state.errors.append("Callback with an unknown state; nothing was saved.")
                else:
                    self._convert(key, code)
                self._send(302, "", location="/")
            elif url.path == "/":
                self._send(200, page(state))
            else:
                self._send(404, "not found")

        def _convert(self, key: str, code: str) -> None:
            status, data = call("POST", f"/app-manifests/{code}/conversions")
            if status != 201:
                state.errors.append(f"{key}: GitHub refused the manifest code ({status}).")
                return
            app = App(key)
            fd = os.open(app.pem_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                handle.write(data["pem"])
            record = {
                "key": key,
                "id": data["id"],
                "slug": data["slug"],
                "name": data["name"],
                "html_url": data["html_url"],
                "permissions": data.get("permissions", {}),
            }
            app.record_path.write_text(json.dumps(record, indent=2) + "\n")
            print(f"created {key}: {data['slug']} (app id {data['id']})", flush=True)

    return Handler


def poll_installations(state: State) -> None:
    while not state.done:
        for key in APPS:
            if state.app_status(key) == "created":
                app = App(key)
                inst = app.find_installation(state.owner, state.repo)
                if inst:
                    app.update(installation_id=inst)
                    print(f"installed {key}: installation {inst}", flush=True)
        time.sleep(3)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()

    APPS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(APPS_DIR, 0o700)
    state = State(args.owner, args.repo)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"open {BASE}/", flush=True)
    poll_installations(state)
    time.sleep(6)  # let the browser load the final page
    server.shutdown()
    print("done: both apps created and installed", flush=True)


if __name__ == "__main__":
    main()
