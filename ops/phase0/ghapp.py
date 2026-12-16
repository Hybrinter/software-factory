"""GitHub App authentication and a minimal REST client.

Standard library only, plus the `openssl` binary for RS256 signing. Used by the
phase 0 scripts; nothing here is an agent and nothing here prints a secret.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API = "https://api.github.com"
CONFIG_DIR = Path(
    os.environ.get("FACTORY_CONFIG_DIR", Path.home() / ".config" / "software-factory")
)
APPS_DIR = CONFIG_DIR / "apps"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def call(
    method: str,
    path: str,
    *,
    token: str | None = None,
    jwt: str | None = None,
    body: Any = None,
) -> tuple[int, Any]:
    """Make one API call. Returns (status, parsed body) and never raises on 4xx/5xx,
    because the phase 0 test asserts on refusals."""
    url = path if path.startswith("https://") else API + path
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "software-factory-phase0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif jwt:
        headers["Authorization"] = f"Bearer {jwt}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as err:
        raw = err.read()
        status = err.code
    if not raw:
        return status, None
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, raw.decode(errors="replace")


class App:
    """One GitHub App: its public record and the path of its private key."""

    def __init__(self, key: str) -> None:
        self.key = key
        self.record_path = APPS_DIR / f"{key}.json"
        self.pem_path = APPS_DIR / f"{key}.pem"

    @property
    def exists(self) -> bool:
        return self.record_path.exists() and self.pem_path.exists()

    @property
    def record(self) -> dict[str, Any]:
        return json.loads(self.record_path.read_text())

    def update(self, **fields: Any) -> None:
        rec = self.record
        rec.update(fields)
        self.record_path.write_text(json.dumps(rec, indent=2) + "\n")

    def jwt(self) -> str:
        now = int(time.time())
        header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = {"iat": now - 30, "exp": now + 540, "iss": str(self.record["id"])}
        signing_input = f"{header}.{_b64url(json.dumps(claims).encode())}"
        signature = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(self.pem_path)],
            input=signing_input.encode(),
            capture_output=True,
            check=True,
        ).stdout
        return f"{signing_input}.{_b64url(signature)}"

    def find_installation(self, owner: str, repo: str) -> int | None:
        status, data = call("GET", f"/repos/{owner}/{repo}/installation", jwt=self.jwt())
        return data["id"] if status == 200 else None

    def token(self) -> str:
        """A fresh installation token (valid one hour)."""
        inst = self.record["installation_id"]
        status, data = call("POST", f"/app/installations/{inst}/access_tokens", jwt=self.jwt())
        if status != 201:
            raise RuntimeError(f"{self.key}: could not get installation token ({status}): {data}")
        return data["token"]
