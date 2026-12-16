# Phase 0: enforcement spike

Scripts that set up and test the GitHub side of the factory (design section 3, phase 0). They
use only the Python standard library and the `openssl` binary, and run inside WSL.

Validation happens on branches of this repository: `sandbox/main` stands in for a target
repository's `main`, and `sandbox/feature/**` for its `feature/**`.

| Script | What it does | Needs |
| --- | --- | --- |
| `create_apps.py` | Creates and installs the `factory-agent` and `factory-gate` GitHub Apps through a local page at `http://localhost:8765/` | The owner's browser |
| `apply_rulesets.py` | Creates or updates the `sandbox-main` and `sandbox-feature` rulesets | `GH_OWNER_TOKEN` |
| `enforcement_test.py` | Acts as both Apps and the owner, and checks that GitHub refuses or allows each step as the design requires | `GH_OWNER_TOKEN` |
| `ghapp.py` | App authentication and a small REST client, shared by the others | |
| `boot_check.sh` | Runs one headless task with each model CLI and appends the outcome to `~/.local/state/software-factory/boot-check.jsonl` | Both CLIs signed in |
| `install_boot_check.sh` | Installs `boot_check.sh` as a systemd user unit that runs once per WSL boot (`remove` uninstalls it) | Lingering enabled |
| `register_boot_task.ps1` | Registers the Windows task that starts WSL at boot, before anyone logs on | Elevated PowerShell |

App records and private keys live in `~/.config/software-factory/apps/` inside WSL. Keys are
written with mode 0600 and never printed.

## Running

From Windows, with the owner signed in to `gh`:

```sh
GH_OWNER_TOKEN="$(gh auth token)" WSLENV=GH_OWNER_TOKEN wsl.exe -- bash -lc \
  'cd /mnt/c/Users/<you>/source/software-factory/ops/phase0 && python3 enforcement_test.py --owner Hybrinter --repo software-factory'
```

Each run creates a new `sandbox/feature/p0-<stamp>` branch and two pull requests. The feature
branch cannot be deleted while the `sandbox-feature` ruleset is active; that is one of the
things the test checks.

## Result on 2026-12-16

21 of 21 steps behaved as required on a public repository under a free personal account, so no
fallback from the design was needed.

- Refused: a direct push, a force-push and a deletion of the feature branch (for both Apps and
  for the owner); a workflow file pushed by either App; a merge with no `factory/gate` check; a
  `factory/gate` status or check run from the agent App; a merge on a look-alike `factory/gate`
  status posted by another source; a merge into the trunk without the owner's review.
- Allowed: the agent App creating the feature branch; the gate App merging a green PR with no
  approval; the owner approving an App-authored PR into the trunk, which then merged.

One finding for the design: the gate App can post an approving review on a PR the agent App
opened. Only the code-owner requirement stopped that review from unlocking the trunk, so the
trunk ruleset must require code-owner review, not just one approval.

## Unattended start

The host side is three pieces:

- `%USERPROFILE%\.wslconfig` caps WSL (`memory=8GB`, `processors=8`, `swap=8GB`) and sets
  `instanceIdleTimeout=-1` under `[general]`. Without that setting WSL stops the distribution
  a few seconds after the last terminal closes; systemd services do not keep it alive.
- The scheduled task from `register_boot_task.ps1` starts the distribution at Windows start-up.
- Lingering (`loginctl enable-linger`) starts the user's systemd units with nobody logged in.

Result on 2026-12-16, after `wsl --shutdown` and a start with no terminal attached: both CLIs
(Claude Code 2.1.348, Antigravity CLI 1.5.32) completed a headless task 12 seconds after WSL
booted, and the distribution was still running 75 seconds later.

After a full Windows reboot the same day, both CLIs passed again 40 seconds after Windows
booted, with no terminal opened. The owner signed in 17 seconds after boot, so that run does not
show a start with nobody logged on. As a substitute, WSL was shut down and started by the
scheduled task alone (S4U logon, session 0): it came up and both CLIs passed 12 seconds later.

Not yet observed: a start-up where nobody signs in at all. The boot check stays installed until
a reboot shows that; phase 4 repeats the test with the real daemon.

Two things differ from what the Antigravity documentation says. Its login is cached in a file,
`~/.gemini/antigravity-cli/antigravity-oauth-token-unified` (mode 0600), as the design assumes,
and not in the OS keyring. And no way to install a chosen CLI version is documented, so the pin
is "the version installed, with `AGY_CLI_DISABLE_AUTO_UPDATE=true`".
