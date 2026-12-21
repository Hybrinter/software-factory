"""GitHub App authentication and the few REST calls the factory makes.

Standard library plus the `openssl` binary for signing. App records and keys live
outside the repository, in ~/.config/software-factory/apps/, and are never printed.
"""

from __future__ import annotations

import base64
import copy
import http.client
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API = "https://api.github.com"
_ORIG_URLOPEN = urllib.request.urlopen
_HTTP_POOL = threading.local()


def config_dir() -> Path:
    return Path(os.environ.get("FACTORY_CONFIG_DIR",
                               Path.home() / ".config" / "software-factory"))


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")
    return Path(os.environ.get("FACTORY_STATE_DIR", Path(base) / "software-factory"))


class GitHubError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"GitHub {status}: {message}")
        self.status = status


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def public(value: Any) -> Any:
    """The same value with this account's home directory written as `~`.

    Paths under the home directory name the account the factory runs as. That is
    nobody's business on GitHub, so nothing this module sends carries one."""
    home = str(Path.home())
    if isinstance(value, str):
        return value.replace(home, "~") if len(home) > 1 else value
    if isinstance(value, dict):
        return {key: public(item) for key, item in value.items()}
    if isinstance(value, list):
        return [public(item) for item in value]
    return value


def _decode_body(status: int, raw: bytes) -> tuple[int, Any]:
    if not raw:
        return status, None
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, raw.decode(errors="replace")


def _call_raw(method: str, path: str, *, token: str | None = None, body: Any = None,
              accept: str = "application/vnd.github+json",
              extra_headers: dict[str, str] | None = None) -> tuple[int, Any, dict[str, str]]:
    """One API call returning (status, parsed body, lowercase headers)."""
    url = path if path.startswith("https://") else API + path
    headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "software-factory"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(public(body)).encode()
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    if urllib.request.urlopen is _ORIG_URLOPEN and url.startswith("https://") \
            and not os.environ.get("HTTPS_PROXY") and not os.environ.get("https_proxy"):
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname or ""
        key = (host, parsed.port or 443)
        target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        conns = getattr(_HTTP_POOL, "conns", None)
        if conns is None:
            conns = {}
            _HTTP_POOL.conns = conns
        for attempt in range(2):
            conn = conns.get(key)
            if conn is None:
                conn = http.client.HTTPSConnection(key[0], key[1], timeout=30)
                conns[key] = conn
            try:
                conn.request(method, target, body=data, headers=headers)
                response = conn.getresponse()
                raw, status = response.read(), response.status
                resp_headers = {k.lower(): v for k, v in response.getheaders()}
                if resp_headers.get("connection", "").lower() == "close":
                    conn.close()
                    conns.pop(key, None)
                parsed_status, parsed_body = _decode_body(status, raw)
                return parsed_status, parsed_body, resp_headers
            except (http.client.RemoteDisconnected, http.client.BadStatusLine,
                    BrokenPipeError, ConnectionResetError) as err:
                try:
                    conn.close()
                except Exception:
                    pass
                conns.pop(key, None)
                if attempt == 0:
                    continue
                raise urllib.error.URLError(err) from err
            except (http.client.HTTPException, OSError) as err:
                try:
                    conn.close()
                except Exception:
                    pass
                conns.pop(key, None)
                if isinstance(err, (TimeoutError, ConnectionError)):
                    raise
                raise urllib.error.URLError(err) from err

    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw, status = response.read(), response.status
            hdrs = getattr(response, "headers", None)
            resp_headers = {k.lower(): v for k, v in hdrs.items()} if hdrs else {}
    except urllib.error.HTTPError as err:
        raw, status = err.read(), err.code
        hdrs = getattr(err, "headers", None)
        resp_headers = {k.lower(): v for k, v in hdrs.items()} if hdrs else {}
    parsed_status, parsed_body = _decode_body(status, raw)
    return parsed_status, parsed_body, resp_headers


def call(method: str, path: str, *, token: str | None = None, body: Any = None,
         accept: str = "application/vnd.github+json") -> tuple[int, Any]:
    """One API call. Returns (status, parsed body); never raises on an HTTP error."""
    status, data, _headers = _call_raw(method, path, token=token, body=body, accept=accept)
    return status, data


def app_record(key: str) -> dict:
    """The public facts about one of the factory's Apps: its id, slug and installation."""
    return json.loads((config_dir() / "apps" / f"{key}.json").read_text())


class App:
    """One of the factory's GitHub Apps ("agent" or "gate")."""

    def __init__(self, key: str) -> None:
        self.key = key
        self.record = app_record(key)
        self.pem_path = config_dir() / "apps" / f"{key}.pem"
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    @property
    def bot_login(self) -> str:
        return f"{self.record['slug']}[bot]"

    def jwt(self) -> str:
        now = int(time.time())
        header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = {"iat": now - 30, "exp": now + 540, "iss": str(self.record["id"])}
        signing_input = f"{header}.{_b64url(json.dumps(claims).encode())}"
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(self.pem_path)],
                                   input=signing_input.encode(), capture_output=True,
                                   check=True).stdout
        return f"{signing_input}.{_b64url(signature)}"

    def token(self) -> str:
        """An installation token, reused until shortly before it expires."""
        with self._lock:
            now = time.time()
            if self._token and self._token[1] > now + 300:
                return self._token[0]
            installation = self.record["installation_id"]
            cache_path = state_dir() / "tokens" / f"{self.key}.json"
            try:
                if cache_path.is_file():
                    cached = json.loads(cache_path.read_text(encoding="utf-8"))
                    if (
                        isinstance(cached, dict)
                        and cached.get("installation_id") == installation
                        and isinstance(cached.get("token"), str)
                        and float(cached.get("expires_at", 0)) > now + 300
                    ):
                        self._token = (cached["token"], float(cached["expires_at"]))
                        return self._token[0]
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass
            status, data = call("POST", f"/app/installations/{installation}/access_tokens",
                                token=self.jwt())
            if status != 201:
                raise GitHubError(status, f"no installation token for the {self.key} App")
            expires_at = time.time() + 3300
            self._token = (data["token"], expires_at)
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(dir=cache_path.parent, prefix=f".{self.key}-")
                try:
                    os.chmod(tmp_name, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        json.dump({
                            "installation_id": installation,
                            "token": data["token"],
                            "expires_at": expires_at,
                        }, handle)
                    os.replace(tmp_name, cache_path)
                except BaseException:
                    Path(tmp_name).unlink(missing_ok=True)
                    raise
            except OSError:
                pass
            return data["token"]


class Client:
    """REST calls for one repository as one identity."""

    def __init__(self, repo: str, token_source) -> None:
        self.repo = repo
        self._token_source = token_source
        self._etag_lock = threading.Lock()
        self._etag_cache: dict[str, tuple[str, Any]] = {}

    @property
    def token(self) -> str:
        return self._token_source() if callable(self._token_source) else self._token_source

    def request(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        if method.upper() not in ("GET", "HEAD"):
            with self._etag_lock:
                self._etag_cache.clear()
        return call(method, f"/repos/{self.repo}{path}", token=self.token, body=body)

    def get(self, path: str) -> Any:
        if type(self).request is not Client.request:
            status, data = self.request("GET", path)
            if status != 200:
                message = data.get("message", "") if isinstance(data, dict) else str(data)
                raise GitHubError(status, f"GET {path}: {message}")
            return data
        with self._etag_lock:
            cached = self._etag_cache.get(path)
        extra = {"If-None-Match": cached[0]} if cached else None
        status, data, headers = _call_raw(
            "GET", f"/repos/{self.repo}{path}", token=self.token, extra_headers=extra
        )
        if status == 304 and cached is not None:
            with self._etag_lock:
                self._etag_cache.pop(path, None)
                self._etag_cache[path] = cached
            return copy.deepcopy(cached[1])
        if status != 200:
            message = data.get("message", "") if isinstance(data, dict) else str(data)
            raise GitHubError(status, f"GET {path}: {message}")
        etag = headers.get("etag")
        if etag:
            with self._etag_lock:
                self._etag_cache.pop(path, None)
                self._etag_cache[path] = (etag, copy.deepcopy(data))
                if len(self._etag_cache) > 256:
                    oldest = next(iter(self._etag_cache))
                    self._etag_cache.pop(oldest, None)
        return data

    def pages(self, path: str) -> list[Any]:
        """Every item of a list endpoint."""
        items, page = [], 1
        joiner = "&" if "?" in path else "?"
        while True:
            batch = self.get(f"{path}{joiner}per_page=100&page={page}")
            if isinstance(batch, dict):  # some endpoints wrap the list
                batch = next(v for v in batch.values() if isinstance(v, list))
            items += batch
            if len(batch) < 100:
                return items
            page += 1

    # -- pull requests -------------------------------------------------------
    def pull(self, number: int) -> dict:
        return self.get(f"/pulls/{number}")

    def open_pulls(self) -> list[dict]:
        return self.pages("/pulls?state=open")

    def approving_logins(self, number: int, head_sha: str) -> set[str]:
        """Logins whose latest review is an approval of exactly `head_sha`."""
        latest: dict[str, dict] = {}
        for review in self.pages(f"/pulls/{number}/reviews"):
            if review.get("user") and review["state"] in ("APPROVED", "CHANGES_REQUESTED",
                                                           "DISMISSED"):
                latest[review["user"]["login"]] = review
        return {login for login, review in latest.items()
                if review["state"] == "APPROVED" and review["commit_id"] == head_sha}

    def status_state(self, sha: str, name: str) -> bool | None:
        """Whether a named check or status reported success on a commit. None if absent."""
        ref = urllib.parse.quote(sha)
        for run in self.pages(f"/commits/{ref}/check-runs"):
            if run["name"] == name and run["status"] == "completed":
                return run["conclusion"] == "success"
        for status in self.pages(f"/commits/{ref}/statuses"):
            if status["context"] == name:  # newest first
                return status["state"] == "success" if status["state"] != "pending" else None
        return None

    def report_check(self, name: str, sha: str, conclusion: str | None, title: str,
                     summary: str) -> None:
        body: dict[str, Any] = {"name": name, "head_sha": sha,
                                "output": {"title": title[:250], "summary": summary[:60000]}}
        if conclusion is None:
            body["status"] = "in_progress"
        else:
            body.update(status="completed", conclusion=conclusion)
        status, data = self.request("POST", "/check-runs", body)
        if status != 201:
            raise GitHubError(status, f"could not report {name}: {data}")

    def merge(self, number: int, sha: str) -> tuple[bool, str]:
        status, data = self.request("PUT", f"/pulls/{number}/merge",
                                    {"merge_method": "merge", "sha": sha})
        message = data.get("message", "") if isinstance(data, dict) else str(data)
        return status == 200, message
