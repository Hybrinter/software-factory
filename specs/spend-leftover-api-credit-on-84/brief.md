# Brief: Leftover API credit on routine builds

Request #84. Kind: feature.

A new setting `api_credit.builds_in_last_week` (off by default). When it is on, and the local date is in the last seven days of the calendar month, the first build attempt of a `routine` component runs on the `claude-api` harness with Sonnet, provided there is a key, the credit's queue is not parked and the month's spend leaves at least 10 USD under `api_credit.monthly_usd`. Otherwise the build runs on the subscription exactly as today. A credit build gets the same prompt, tools, image, mounts and network as any build; only the login differs (`--bare` and the API key passed as a secret, never in the command line or the builder's environment). It is recorded as a `build` run with harness `claude-api` and its cost, so it counts against the monthly limit, and the weekly report shows it in its own rows.

Not built: no change to `factory.yaml` (you turn the setting on), no change for `core` components or for second and third attempts, no cap on what one build may cost once it has started, and no change to the `quota_report` figures in `daemon.py`. `config.py`, `agents.py` and `daemon.py`'s neighbours are owner-review paths under the contract's `automerge`, so the `credit-policy` and `credit-agent` components will wait for your review.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | `load_config` reads `api_credit.builds_in_last_week` into `Config.credit_builds_in_last_week`: `False` when the key or the whole `api_credit` block is absent, `True` when set to true. `DEFAULT_ROUTES["build.credit"]` is `Route("claude-api", ("sonnet",))`, and the repository's own `factory.yaml` loads with the setting off. | exact | exact (request: new setting, off by default; claude-api harness, Sonnet) | Asserts credit_builds_in_last_week is False for an empty Config, YAML without api_credit, with only monthly_usd 50, with the key false, and the repo factory.yaml; True when the key is true; build.credit route equals Route("claude-api", ("sonnet",)). |
| A2 | `credit.in_last_week` is true for exactly the last 7 days of every month of 2027 and 2028 (e.g. 2026-12-24 false, 2026-12-25 true, 2027-02-21 false, 2027-02-22 true, 2028-02-22 false, 2028-02-23 true). `credit.build_on_credit` is true only when enabled, `routine`, attempt 1, in the last week, and `monthly_usd - spent_usd >= 10`: with monthly 50, spent 40.0 is true and 40.01 is false; `core`, attempt 2, disabled, or a day outside the window each make it false. | exact | 7 days; reserve 10.00 USD (remaining >= 10 qualifies) (request: last seven days of the calendar month; reserve of at least 10 USD) | Asserts in_last_week is true exactly for the final 7 days of every 2027–2028 month plus six boundary dates, and build_on_credit is True at spent 40.0 of 50.0 but False for 40.01, core class, attempt 2, disabled, or 2026-12-24. |
| A3 | `Agents.build(credit=True)`, against a stand-in sandbox, makes one `run` call that equals the `credit=False` call with the same arguments in vendor, image, mount targets and writability, `env`, `stdin`, `inner_sandbox`, limits and every `argv` element, except `--bare` in place of `--setting-sources user` and `secret_env == {"ANTHROPIC_API_KEY": key}`. The key's value and the name `ANTHROPIC_API_KEY` occur 0 times in `argv`, `env` and `stdin`; the OAuth token's value occurs 0 times anywhere in the call; `env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1"`. The result's harness is `claude-api` and its `cost_usd` is the stream's `total_cost_usd`. | exact | exact; 0 occurrences of the key outside secret_env (request: same prompt, tools, container and network rules; key not readable by name or by value) | Building with credit=True versus False makes one sandbox call each, identical except argv swaps "--setting-sources user" for "--bare" and secret_env holds only the API key; key and OAuth token leak counts equal 0, harness "claude-api", cost_usd equals 1.37. |
| A4 | With the setting on, a key, `today` = 2026-12-28 and nothing spent, the fixture's routine component is built once with `credit=True` and model `sonnet`, also when the `claude` queue is parked, and merges. Its run row has stage `build`, attempt 1, harness `claude-api`, model `sonnet` and the scripted cost 1.25; `store.credit_spent(0)` is 1.25; `claude_quota` was not called for it. | exact | exact; cost 1.25 USD to 1e-9 (request: first attempt of a routine component runs on the credit, recorded with harness and cost, counts against the monthly limit) | With credit builds enabled on 2026-12-28, claude parked or not, asserts state MERGED, one build call with credit True and model sonnet, one build run at attempt 1 with harness claude-api, cost and credit_spent within 1e-9 of 1.25, zero quota calls. |
| A5 | In each of these cases the build call carries no `credit` keyword, its run row has harness `claude` and the model of the usual route, and a parked `claude` queue stops it as today: setting absent (default `Config`); setting on but `today` = 2026-12-24; credit queue parked; 40.01 spent of 50; no key (`has_credit` false); a `core` component (model `opus`); the second attempt after a first credit attempt that failed with `error` (model `opus`). | regression | exact, 7 cases (request: off or absent changes nothing; parked, reserve reached or key missing falls back; only first attempts of routine components) | Asserts all 7 cases pass: six make no build while claude is parked, then one non-credit claude build merging (sonnet; opus for core); the seventh's failed credit attempt 1 is followed by a non-credit opus attempt 2. |
| A6 | A credit build that returns failure `credit` (or `usage_limit`) parks `claude-api` until the first day of next month, leaves `claude` unparked and `state.attempts` at 0; the next step builds attempt 1 on the subscription with `sonnet` and no `credit` keyword, and the component merges with `attempts == 1`. The store holds 2 build runs, harness `claude-api` then `claude`, both attempt 1. | exact | exact (existing convention for runs on the credit (`park_credit`); request: falls back to the subscription) | For a first credit build failing with "credit" or "usage_limit", asserts claude-api is parked until day 1 of next month, claude unparked, attempts 0, state READY; then a non-credit sonnet build merges with attempts 1 and runs [(claude-api,1),(claude,1)]. |
| A7 | With one subscription build and one credit build (cost 1.50) in the week, `report.measure` gives `stages["build (API credit)"]` with `runs == 1` and `credit == 1.5`, and `stages["build"]` with `runs == 1` and `credit == 0`; `report.weekly` contains `\| build (API credit) \| 1 \|` and `$1.50 \|`. A component merged from a credit build appears as `\| sonnet (API credit) \| 1 \| 100% \| 1.0 \|`. With no credit build, `measure` has no `build (API credit)` key and no `(API credit)` builder. | exact | exact; 1.50 USD printed to 2 decimals (request: shows in the weekly report apart from subscription builds; labels are a default chosen here) | With one $0.80 claude build and one $1.50 claude-api build, measure gives "build (API credit)" runs 1, credit 1.5 and "build" runs 1, credit 0; weekly has one matching row each; without the credit run, no "(API credit)" entries. |

**Known gaps.** These checks do not say the same thing as their rows. Approving the brief accepts the difference.

- A3: the check asserts "Building with credit=True versus False makes one sandbox call each, identical except argv swaps "--setting-sources user" for "--bare" and secret_env holds only the API key; key and OAuth token leak counts equal 0, harness "claude-api", cost_usd equals 1.37."; The check never asserts env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "1" (identical env in both calls does not show it is set), and it does not clearly count occurrences of the name ANTHROPIC_API_KEY in argv, env and stdin.
- A7: the check asserts "With one $0.80 claude build and one $1.50 claude-api build, measure gives "build (API credit)" runs 1, credit 1.5 and "build" runs 1, credit 0; weekly has one matching row each; without the credit run, no "(API credit)" entries."; The check does not assert the merged-component builder row `\| sonnet (API credit) \| 1 \| 100% \| 1.0 \|`, nor clearly the `$1.50 \|` two-decimal rendering in the weekly output.

## Questions, and the defaults taken

The plan below assumes each default. Reply on this pull request to change one.

1. Should a credit build go ahead while the subscription's `claude` queue is parked on a usage limit? Options: Yes: an eligible first attempt runs on the credit even when the subscription is parked; No: when the subscription is parked, no build starts at all. **Default taken: Yes: an eligible first attempt runs on the credit even when the subscription is parked.**
2. The reserve is checked before a build starts. May one build's own cost go into the 10 USD reserve? Options: Yes: check before the start only; one build may overshoot by its own cost; No: raise the reserve by a per-build allowance (name the amount). **Default taken: Yes: check before the start only; one build may overshoot by its own cost.**
3. How should the weekly report show credit builds apart? Options: Own rows in the existing tables: `build (API credit)` under Quota and `sonnet (API credit)` under Builders; One added sentence with the count and cost, tables unchanged. **Default taken: Own rows in the existing tables: `build (API credit)` under Quota and `sonnet (API credit)` under Builders.**
4. Where does the credit builder's model come from? Options: A new default route `build.credit` (claude-api, sonnet), overridable under `routing` like every other job; Fixed in code as Sonnet. **Default taken: A new default route `build.credit` (claude-api, sonnet), overridable under `routing` like every other job.**

## Assumptions

- "Last seven days of the calendar month" is the local date of the machine the daemon runs on, `day > days_in_month - 7`: 25 to 31 December, 22 to 28 February. The design's "billing month" is taken as the calendar month, as the request says and as `park_credit` already does.
- The reserve is a constant, 10 USD (`credit.BUILD_RESERVE_USD`), not a setting. Exactly 10 USD remaining still qualifies. With `monthly_usd` under 10 no build ever runs on the credit.
- The month's spend is the factory's own count (`store.credit_spent`) over the current local month by the system clock, as `credit_ready()` counts it.
- A credit build that hits the credit's limit (`credit` or `usage_limit`) parks the credit until next month, as reviews and condensing do today, and is not counted as an attempt. Any other failed credit build counts as attempt 1; attempt 2 is Opus on the subscription.
- The run is recorded with stage `build` (not a new stage), so attempt counting, recovery and the gate see it as any build; only the harness column tells it apart.
- The commit message of a credit build is unchanged (`Built by sonnet, attempt 1.`); the daemon's log line says `on the API credit`.
- `--bare` reads no `CLAUDE.md` or settings; the trusted `CLAUDE.md` still reaches the builder through `--append-system-prompt-file`, as today.
- `quota_report` in `daemon.py` (quota per merged component by model) is left as it is and counts a credit build under `sonnet`.
- README and design documents are not changed.

## Interfaces

All names follow the existing code. Nothing in `tests/fakes.py` or `tests/conftest.py` changes; checks use `World`, `FakeAgents` and `fx` as they are.

### `src/factory/config.py`
- `Config.credit_builds_in_last_week: bool = False`, read by `load_config` from `api_credit.builds_in_last_week` (`bool(...)`, absent means `False`).
- `DEFAULT_ROUTES["build.credit"] = Route("claude-api", ("sonnet",))`. A `routing: build.credit` entry in `factory.yaml` overrides it like any route. Only `route.model(1)` is used.

### `src/factory/credit.py` (new, pure, no I/O)
- `BUILD_RESERVE_USD: float = 10.0`
- `in_last_week(day: datetime.date) -> bool`: `True` iff `day.day > days_in_month - 7` (31-day month: 25 to 31; 30-day: 24 to 30; February: 22 to 28, or 23 to 29 in a leap year).
- `build_on_credit(*, enabled: bool, day: datetime.date, klass: str, attempt: int, spent_usd: float, monthly_usd: float) -> bool`: `True` iff `enabled and klass == "routine" and attempt == 1 and in_last_week(day) and monthly_usd - spent_usd >= BUILD_RESERVE_USD`. Never raises.

### `src/factory/agents.py`
- `Agents.build(..., credit: bool = False) -> AgentResult` (new keyword, all others unchanged). With `credit=True` the call to `Sandbox.run` differs from a `credit=False` build with the same arguments in exactly two ways: `argv` has `--bare` where the other has `--setting-sources user`, and `secret_env == {"ANTHROPIC_API_KEY": self.api_key}` where the other has `{"CLAUDE_CODE_OAUTH_TOKEN": ...}`. Vendor (`sandbox.CLAUDE`), image, every other `argv` element (model, `--allowedTools` = `BUILDER_TOOLS`, `--json-schema`, `--append-system-prompt-file`), mount targets and writability, `env` (including `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1`), `stdin`, `inner_sandbox=True`, cpus, memory and timeout are equal. Neither the key's value nor the name `ANTHROPIC_API_KEY` appears in `argv`, `env` or `stdin`; the OAuth token is not passed at all. The returned result has `harness == "claude-api"`; `cost_usd` is the stream's `total_cost_usd`.
- A check can pass a stand-in sandbox with `run(vendor, image, argv, *, mounts, env, secret_env, stdin, timeout_s, cpus, memory_gb, inner_sandbox, on_line, log) -> sandbox.Completed`, `tool_mounts() -> list` and `remove_tree(path)`.
- The caller checks `has_credit` first; `credit=True` without a key is not part of this feature.

### `src/factory/daemon.py`
- `Daemon.today: Callable[[], datetime.date]`, an instance attribute set in `__init__`, default `datetime.date.today`. Tests replace it: `world.daemon.today = lambda: datetime.date(2026, 12, 28)`. It decides only the last-seven-days test.
- `Daemon.credit_build_ready(klass: str, attempt: int) -> bool`: `True` iff `self.agents.has_credit`, `self.store.parked("claude-api")` is `None`, and `credit.build_on_credit(enabled=config.credit_builds_in_last_week, day=self.today(), klass=klass, attempt=attempt, spent_usd=<this month's spend>, monthly_usd=config.credit_monthly_usd)`. The month's spend is `store.credit_spent(<start of the current local month by the system clock>)`, the same window `credit_ready()` uses.
- `Daemon.build(feature, state)`: `attempt = state.attempts + 1`; when `credit_build_ready(klass, attempt)` the build runs on the credit:
  - it goes ahead even while `store.parked("claude")` is set (see question 1); when not on the credit, a parked `claude` queue returns `False` as today;
  - route is `config.routes["build.credit"]`, model `route.model(1)`; the run is recorded with `store.start_run(target, slug, component, "build", attempt, "claude-api", model)` and finished with the result's `cost_usd`;
  - `self.agents.build(...)` gets the same keywords as today plus `credit=True`. When not on the credit the `credit` keyword is not passed at all;
  - `agents.claude_quota()` is not called after a credit build;
  - the daemon goes by its own choice, not by `result.harness` (the test stand-in returns `"claude"`).
- After a credit build: `result.failure in ("usage_limit", "credit")` calls `park_credit(result.summary or ...)`, does not park `claude`, does not count the attempt (`state.attempts` unchanged), keeps partial work as today, and the step returns `True`; the next step builds attempt 1 on the subscription. Any other result is handled as today: a failure counts as attempt 1, and attempt 2 uses `routes["build.routine"].model(2)` on the subscription.

### `src/factory/report.py`
- `measure(...)["stages"]`: runs with `stage == "build"` and `harness == "claude-api"` are counted under the key `"build (API credit)"` (same row shape; cost in `"credit"`); `"build"` holds only subscription builds. With no credit build the key is absent.
- `measure(...)["builders"]`: a merged component whose last counted build has harness `claude-api` is counted under `f"{model} (API credit)"`, e.g. `"sonnet (API credit)"`. A build that ended with failure `credit` is not a counted attempt, like `usage_limit` and `interrupted` today.
- `weekly(...)` prints these through the existing tables: a Quota row starting `| build (API credit) | <runs> |` and ending `$<cost, 2 decimals> |`, and a Builders row starting `| sonnet (API credit) |`.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

No protected file is changed: `factory.yaml` stays as it is and the owner adds `api_credit.builds_in_last_week: true` there. `tests/fakes.py` and `tests/conftest.py` are not changed; `FakeAgents.build(**kw)` already records a `credit` keyword. `tests/acceptance/` does not exist yet and is created by the seven new checks, which `pytest tests` finds; they import `fakes` and `conftest` as `tests/properties` does. `src/factory/config.py` and `src/factory/agents.py` are `needs: [owner]` in the contract's `automerge`, so two components wait for the owner's review; `daemon.py` also needs the `props` check. No file of the nightly `mutation` check is touched. Other work in progress: I could not see the plan of `make-landing-auto-take-83`; if it adds a setting or a landing step it will touch `src/factory/config.py` and `src/factory/daemon.py`, the same files as `credit-policy` and `credit-builds` (small, separate hunks: one `Config` field and the `build` method).

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| credit-policy | The setting, the `build.credit` route and the pure rule for when a build may go on the credit. | `src/factory/config.py`, `src/factory/credit.py` | A1, A2 | nothing |
| credit-agent | `Agents.build(credit=True)`: the same builder run, signed in with the API key in bare mode. | `src/factory/agents.py` | A3 | nothing |
| credit-builds | The daemon chooses the credit for an eligible first attempt, records it, and falls back to the subscription. | `src/factory/daemon.py` | A4, A5, A6 | credit-policy, credit-agent |
| credit-report | The weekly report counts builds on the credit in rows of their own. | `src/factory/report.py` | A7 | credit-builds |
