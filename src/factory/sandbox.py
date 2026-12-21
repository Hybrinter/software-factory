"""Containers for agent runs (design sections 2.6.1 and 2.6.3).

An agent runs in a rootless Podman container on a network with no route out. The
only host it can reach is an allowlisting proxy (`factory.proxy`) that tunnels to
that vendor's model endpoint and nowhere else. Each vendor has its own network and
proxy, so a Claude run cannot reach Google and a Gemini run cannot reach Anthropic.

Claude Code needs `bubblewrap` and `socat` inside the container before it will strip
credentials from the commands it starts. A target repository's image should not have
to carry them, so the factory builds a small bundle once and mounts it read-only.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

TOOLS_IMAGE = "docker.io/library/alpine:3.20"
# Every agent and check container says which session started it. A daemon clears its
# own session's containers when it starts again after being stopped (design 2.6.2).
SESSION_LABEL = "factory.session"
PROXY_IMAGE = "docker.io/library/python:3.13-slim"
PROXY_PORT = 3128

# Copies the two tools with the musl loader and libraries they need, so they run in
# any image whatever its own C library.
TOOLS_SCRIPT = r"""
set -e
apk add -q --no-cache bubblewrap socat
mkdir -p /out/lib /out/libexec /out/bin
cp /usr/bin/bwrap /usr/bin/socat /out/libexec/
for tool in bwrap socat; do ldd /usr/bin/$tool | awk '/=>/ {print $3}'; done | sort -u |
  while read -r lib; do cp -L "$lib" /out/lib/; done
cp -L /lib/ld-musl-x86_64.so.1 /out/lib/
for tool in bwrap socat; do
  {
    printf '#!/bin/sh\nexec /opt/factory/lib/ld-musl-x86_64.so.1 '
    printf -- '--library-path /opt/factory/lib /opt/factory/libexec/%s "$@"\n' "$tool"
  } > /out/bin/$tool
  chmod 755 /out/bin/$tool
done
"""


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")
    return Path(os.environ.get("FACTORY_CACHE_DIR", Path(base) / "software-factory"))


@dataclass(frozen=True)
class Vendor:
    name: str
    subnet: str
    proxy_ip: str
    allowed: tuple[str, ...]  # host:port pairs the proxy will tunnel to

    @property
    def network(self) -> str:
        return f"factory-net-{self.name}"

    @property
    def proxy_container(self) -> str:
        return f"factory-proxy-{self.name}"

    @property
    def proxy_url(self) -> str:
        return f"http://{self.proxy_ip}:{PROXY_PORT}"


# Found by running each CLI behind a proxy that refused everything and adding only
# what the run could not do without. Telemetry and avatar hosts stay refused.
CLAUDE = Vendor("claude", "10.89.81.0/24", "10.89.81.2", ("api.anthropic.com:443",))
AGY = Vendor("agy", "10.89.82.0/24", "10.89.82.2",
             ("daily-cloudcode-pa.googleapis.com:443", "www.googleapis.com:443",
              "oauth2.googleapis.com:443"))


@dataclass
class Completed:
    exit_code: int | None
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False
    stopped: bool = False  # ended early because `on_line` asked for it


@dataclass(frozen=True)
class Mount:
    source: Path | str
    target: str
    writable: bool = False

    def argument(self) -> str:
        return f"{self.source}:{self.target}:{'rw' if self.writable else 'ro'}"


class Sandbox:
    def __init__(self, podman: str = "podman") -> None:
        self.podman = podman
        self._tools: Path | None = None
        self._proxy_lock = threading.Lock()
        self._proxy_locks: dict[str, threading.Lock] = {}
        self._proxy_ok: dict[str, tuple[float, str]] = {}
        self._proxy_src_cache: tuple[int, bytes] | None = None

    def _podman(self, *args: str, check: bool = True, timeout: int = 600
                ) -> subprocess.CompletedProcess[str]:
        done = subprocess.run([self.podman, *args], capture_output=True, text=True,
                              timeout=timeout)
        if check and done.returncode != 0:
            raise RuntimeError(f"podman {' '.join(args[:2])}: {done.stderr.strip()[-400:]}")
        return done

    # -- the tools bundle ----------------------------------------------------------
    def tools(self) -> Path:
        """The directory holding `bwrap` and `socat`, built on first use."""
        if self._tools:
            return self._tools
        key = hashlib.sha256((TOOLS_IMAGE + TOOLS_SCRIPT).encode()).hexdigest()[:16]
        path = cache_dir() / "tools" / key
        if not (path / ".ok").exists():
            building = path.with_name(f"{key}.building-{uuid.uuid4().hex[:8]}")
            building.mkdir(parents=True)
            self._podman("run", "--rm", "--volume", f"{building}:/out:rw", TOOLS_IMAGE,
                         "sh", "-c", TOOLS_SCRIPT)
            (building / ".ok").write_text(TOOLS_IMAGE + "\n")
            shutil.rmtree(path, ignore_errors=True)
            building.rename(path)
        self._tools = path
        return path

    def tool_mounts(self) -> list[Mount]:
        tools = self.tools()
        return [Mount(tools, "/opt/factory"),
                Mount(tools / "bin" / "bwrap", "/usr/local/bin/bwrap"),
                Mount(tools / "bin" / "socat", "/usr/local/bin/socat")]

    # -- the way out -----------------------------------------------------------------
    def ensure_proxy(self, vendor: Vendor) -> None:
        """Make sure the vendor's network exists and its proxy is running."""
        proxy_path = Path(__file__).with_name("proxy.py")
        mtime = proxy_path.stat().st_mtime_ns
        with self._proxy_lock:
            if self._proxy_src_cache is not None and self._proxy_src_cache[0] == mtime:
                source = self._proxy_src_cache[1]
            else:
                source = proxy_path.read_bytes()
                self._proxy_src_cache = (mtime, source)
            config = hashlib.sha256(source + " ".join(vendor.allowed).encode()).hexdigest()[:16]
            cached = self._proxy_ok.get(vendor.name)
            if cached and cached[1] == config and (time.monotonic() - cached[0]) < 60.0:
                return
            lock = self._proxy_locks.setdefault(vendor.name, threading.Lock())
        with lock:
            with self._proxy_lock:
                cached = self._proxy_ok.get(vendor.name)
                if cached and cached[1] == config and (time.monotonic() - cached[0]) < 60.0:
                    return
            if self._podman("network", "exists", vendor.network, check=False).returncode != 0:
                self._podman("network", "create", "--internal", "--disable-dns",
                             "--subnet", vendor.subnet, vendor.network)
            inspect = self._podman(
                "container", "inspect", "--format",
                '{{.State.Running}} {{index .Config.Labels "factory.proxy"}}',
                vendor.proxy_container, check=False)
            if inspect.returncode == 0 and inspect.stdout.split() == ["true", config]:
                with self._proxy_lock:
                    self._proxy_ok[vendor.name] = (time.monotonic(), config)
                return
            script = cache_dir() / "proxy" / config / "proxy.py"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_bytes(source)
            self._podman(
                "run", "--detach", "--replace", "--name", vendor.proxy_container,
                "--label", f"factory.proxy={config}", "--stop-timeout", "1",
                "--network", f"{vendor.network}:ip={vendor.proxy_ip}", "--network", "podman",
                "--security-opt", "no-new-privileges", "--read-only", "--memory", "256m",
                "--volume", f"{script}:/proxy.py:ro", PROXY_IMAGE,
                "python", "/proxy.py", "--port", str(PROXY_PORT), *vendor.allowed)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                logs = self._podman("logs", vendor.proxy_container, check=False).stdout
                if '"listening"' in logs:
                    with self._proxy_lock:
                        self._proxy_ok[vendor.name] = (time.monotonic(), config)
                    return
                time.sleep(0.3)
            raise RuntimeError(f"the {vendor.name} proxy did not start")

    def proxy_log(self, vendor: Vendor, since: float | None = None) -> list[str]:
        args = ["logs"]
        if since is not None:
            args += ["--since", str(int(since))]
        return self._podman(*args, vendor.proxy_container, check=False).stdout.splitlines()

    # -- one agent container ---------------------------------------------------------
    def run(self, vendor: Vendor, image: str, argv: list[str], *, mounts: list[Mount],
            env: dict[str, str], secret_env: dict[str, str] | None = None,
            stdin: str | None = None, timeout_s: int = 1800, cpus: float = 2,
            memory_gb: float = 4, inner_sandbox: bool = False,
            on_line: Callable[[str], bool] | None = None,
            log: Path | None = None) -> Completed:
        """Run one command in an agent container and wait for it.

        `secret_env` values reach the container through podman's own environment, so
        they never appear on a command line. `on_line` sees each line of stdout as it
        arrives; returning True stops the run."""
        self.ensure_proxy(vendor)
        name = f"factory-agent-{uuid.uuid4().hex[:12]}"
        command = [self.podman, "run", "--rm", "--name", name, "--network", vendor.network,
                   "--label", f"{SESSION_LABEL}={os.environ.get('FACTORY_SESSION', 'manual')}",
                   "--security-opt", "no-new-privileges", "--cpus", str(cpus),
                   "--memory", f"{memory_gb}g", "--pids-limit", "4096", "--workdir", "/work"]
        if inner_sandbox:
            # Claude Code's own sandbox sets a namespaced sysctl, so /proc/sys must be
            # writable. Inside a rootless container that reaches nothing on the host.
            command += ["--security-opt", "unmask=/proc/sys"]
        if stdin is not None:
            command.append("--interactive")
        for mount in mounts:
            command += ["--volume", mount.argument()]
        proxied = {"HTTPS_PROXY": vendor.proxy_url, "HTTP_PROXY": vendor.proxy_url,
                   "https_proxy": vendor.proxy_url, "http_proxy": vendor.proxy_url}
        for key, value in {**proxied, **env}.items():
            command += ["--env", f"{key}={value}"]
        for key in secret_env or {}:
            command += ["--env", key]  # name only: the value comes from our environment
        command += [image, *argv]

        host_env = {key: os.environ[key] for key in ("PATH", "HOME", "XDG_RUNTIME_DIR")
                    if key in os.environ}
        host_env.update(secret_env or {})
        stderr_path = cache_dir() / "tmp" / f"{name}.stderr"
        stderr_path.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        state = {"timed_out": False, "stopped": False}
        lines: list[str] = []

        def kill() -> None:
            subprocess.run([self.podman, "rm", "--force", "--time", "0", name],
                           capture_output=True)

        def on_timeout() -> None:
            state["timed_out"] = True
            kill()

        with stderr_path.open("wb") as stderr_file:
            process = subprocess.Popen(
                command, env=host_env, stdout=subprocess.PIPE, stderr=stderr_file,
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL)
            timer = threading.Timer(timeout_s, on_timeout)
            timer.start()
            try:
                if stdin is not None:
                    def feed() -> None:
                        try:
                            process.stdin.write(stdin.encode())
                            process.stdin.close()
                        except OSError:
                            pass
                    threading.Thread(target=feed, daemon=True).start()
                log_file = log.open("w", encoding="utf-8") if log else None
                try:
                    for raw in process.stdout:
                        line = raw.decode("utf-8", "replace")
                        lines.append(line)
                        if log_file:
                            log_file.write(line)
                            log_file.flush()
                        if on_line and not state["stopped"] and on_line(line):
                            state["stopped"] = True
                            kill()
                finally:
                    if log_file:
                        log_file.close()
                process.wait()
            finally:
                timer.cancel()
                if process.poll() is None or state["timed_out"] or state["stopped"]:
                    kill()
        stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
        stderr_path.unlink(missing_ok=True)
        return Completed(process.returncode, "".join(lines), stderr,
                         time.monotonic() - started, timed_out=state["timed_out"],
                         stopped=state["stopped"])

    def remove_tree(self, path: Path) -> None:
        """Delete a directory an agent container wrote into."""
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            subprocess.run([self.podman, "unshare", "rm", "-rf", str(path)], capture_output=True)
            shutil.rmtree(path, ignore_errors=True)

    def reset_proxies(self) -> int:
        """Remove every vendor's proxy, so that the next agent run starts a new one.

        A daemon does this when it starts. A proxy the last daemon started may have
        lost the process that keeps its container when that daemon was stopped with
        everything it had started; such a proxy still shows as running."""
        with self._proxy_lock:
            self._proxy_ok.clear()
        listed = self._podman("ps", "--all", "--quiet", "--filter", "label=factory.proxy",
                              check=False)
        containers = listed.stdout.split()
        if containers:
            self._podman("rm", "--force", "--time", "0", *containers, check=False)
        return len(containers)

    def clear_session(self, session: str, scratch: Path | None = None) -> int:
        """Remove what a stopped daemon left behind: the containers that carry its label
        and everything in its scratch directory. Returns how many things were removed."""
        listed = self._podman("ps", "--all", "--quiet", "--filter",
                              f"label={SESSION_LABEL}={session}", check=False)
        containers = listed.stdout.split()
        if containers:
            self._podman("rm", "--force", "--time", "0", *containers, check=False)
        removed = len(containers)
        if scratch and scratch.is_dir():
            for entry in scratch.iterdir():
                self.remove_tree(entry)
                removed += 1
        return removed
