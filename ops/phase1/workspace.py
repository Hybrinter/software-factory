"""A scratch clone for scripted commits, shared by the phase 1 tests."""

from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

from scenario import SYMLINK


class Workspace:
    def __init__(self, path: Path, remote: str | None = None) -> None:
        self.path = path
        path.mkdir(parents=True, exist_ok=True)
        if remote:
            self.git("clone", "-q", "--no-checkout", remote, ".")
        else:
            self.git("init", "-q", "-b", "trunk")
        self.git("config", "user.name", "factory-phase1")
        self.git("config", "user.email", "factory-phase1@users.noreply.github.com")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args: str, token: str | None = None, check: bool = True) -> str:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        if token:
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            env.update(GIT_CONFIG_COUNT="2",
                       GIT_CONFIG_KEY_0="http.https://github.com/.extraheader",
                       GIT_CONFIG_VALUE_0=f"Authorization: Basic {basic}",
                       GIT_CONFIG_KEY_1="credential.helper", GIT_CONFIG_VALUE_1="")
        done = subprocess.run(["git", *args], cwd=self.path, env=env, capture_output=True,
                              text=True)
        if check and done.returncode != 0:
            raise RuntimeError(f"git {' '.join(args[:2])}: {done.stderr.strip()[:400]}")
        return done.stdout.strip()

    def commit(self, parent: str | None, files: dict[str, str | None], message: str,
               replace_all: bool = False) -> str:
        """Commit `files` on top of `parent`. None deletes; a `symlink:` value links."""
        if parent:
            self.git("checkout", "-q", "--detach", "--force", parent)
            self.git("clean", "-q", "-fdx")
        if replace_all:
            self.git("rm", "-q", "-r", "--ignore-unmatch", ".")
        for name, content in files.items():
            target = self.path / name
            if content is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if content.startswith(SYMLINK):
                os.symlink(content[len(SYMLINK):], target)
            else:
                target.write_text(content, newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def push(self, token: str, sha: str, branch: str, force: bool = False) -> None:
        self.git("push", "-q", *(["--force"] if force else []), "origin",
                 f"{sha}:refs/heads/{branch}", token=token)
