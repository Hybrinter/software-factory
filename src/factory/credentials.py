"""The credentials the daemon holds, and the search that keeps them out of anything
it publishes (design section 2.6.3).

Inside an agent container a credential is within reach of the agent, and a prompt
injection could try to copy it into a commit or a comment. The daemon knows every
credential value, so before it pushes a commit or posts any agent text it searches
for each one, raw and encoded. A match stops the run and nothing is published.

This is one layer, not a proof: it finds a credential that was copied, base64-encoded
or hex-encoded, not one that was encrypted or split into pieces.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path

from factory.git import Repo
from factory.github import config_dir

# Shorter values would match by accident; no real credential is this short.
MIN_SECRET_LENGTH = 16


def claude_token_path() -> Path:
    return config_dir() / "secrets" / "claude-oauth-token"


def agy_login_dir() -> Path:
    return Path(os.environ.get("FACTORY_AGY_LOGIN_DIR",
                               Path.home() / ".gemini" / "antigravity-cli"))


AGY_LOGIN_FILES = ("antigravity-oauth-token-unified", "antigravity-oauth-token-unified-session")


def _strings(value) -> list[str]:
    """Every string inside a parsed JSON value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return []


def load_secrets() -> dict[str, str]:
    """Every credential value the daemon can hand to an agent container, by name."""
    found: dict[str, str] = {}
    for name, path in (("CLAUDE_CODE_OAUTH_TOKEN", claude_token_path()),
                       ("ANTHROPIC_API_KEY", config_dir() / "secrets" / "anthropic-api-key")):
        if path.exists():
            found[name] = path.read_text().strip()
    found.update(login_tokens(agy_login_dir()))
    return {name: value for name, value in found.items() if len(value) >= MIN_SECRET_LENGTH}


def login_tokens(folder: Path) -> dict[str, str]:
    """The tokens in an Antigravity login directory, by name."""
    login = folder / AGY_LOGIN_FILES[0]
    if not login.exists():
        return {}
    text = login.read_text()
    try:
        tokens = _strings(json.loads(text).get("token", {}))
    except (json.JSONDecodeError, AttributeError):
        tokens = [text.strip()]
    return {f"agy login token {index}": token for index, token in
            enumerate((t for t in tokens if len(t) >= MIN_SECRET_LENGTH), 1)}


def _base64_cores(value: bytes) -> set[bytes]:
    """The base64 text of `value` as it appears inside any longer encoded string.

    Base64 works in groups of three bytes, so the same bytes encode three ways,
    depending on where they start. For each start, keep only the characters that the
    value alone decides."""
    cores = set()
    for offset in range(3):
        encoded = base64.b64encode(b"\0" * offset + value).rstrip(b"=")
        lead = (0, 2, 3)[offset]  # characters that also depend on what came before
        trail = 1 if (offset + len(value)) % 3 else 0  # ... and on what comes after
        core = encoded[lead:len(encoded) - trail]
        if len(core) >= MIN_SECRET_LENGTH:
            cores.add(core)
            cores.add(core.replace(b"+", b"-").replace(b"/", b"_"))  # URL-safe alphabet
    return cores


@dataclass(frozen=True)
class Leak:
    secret: str  # the credential's name, never its value
    where: str
    encoding: str

    def __str__(self) -> str:
        return f"{self.secret} ({self.encoding}) in {self.where}"


class Scanner:
    def __init__(self, secrets: dict[str, str]) -> None:
        self.needles: list[tuple[str, str, bytes]] = []
        self._known: set[bytes] = set()
        self.learn(secrets)

    def learn(self, secrets: dict[str, str]) -> None:
        """Search for these too. Antigravity renews its access token while it runs, so a
        long run can hold one that did not exist when the daemon started."""
        for name, text in secrets.items():
            value = text.encode()
            if len(value) < MIN_SECRET_LENGTH or value in self._known:
                continue
            self._known.add(value)
            self.needles.append((name, "raw", value))
            self.needles += [(name, "base64", core) for core in sorted(_base64_cores(value))]
            self.needles.append((name, "hex", value.hex().encode()))
            self.needles.append((name, "hex", value.hex().upper().encode()))
            self.needles.append((name, "reversed", value[::-1]))

    def scan(self, data: bytes | str, where: str) -> list[Leak]:
        blob = data.encode("utf-8", "surrogateescape") if isinstance(data, str) else data
        seen, leaks = set(), []
        for name, encoding, needle in self.needles:
            if (name, encoding) not in seen and needle in blob:
                seen.add((name, encoding))
                leaks.append(Leak(name, where, encoding))
        return leaks

    def scan_commit(self, repo: Repo, base: str, head: str) -> list[Leak]:
        """Search everything a push of `head` would publish beyond `base`: each changed
        file, each path, and the commit messages."""
        leaks = []
        for entry in repo.diff(base, head):
            leaks += self.scan(entry.path, f"the path `{entry.path}`")
            if not entry.deleted and entry.new_mode != "160000":
                leaks += self.scan(repo.blob(entry.new_sha), f"`{entry.path}`")
        log = repo.run("log", "--format=%an%n%ae%n%cn%n%ce%n%B", f"{base}..{head}").stdout
        leaks += self.scan(log, "a commit message")
        return leaks
