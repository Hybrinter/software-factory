# Reference: Warp's Open Factory Spec (OFS)

A summary the council chair compiled on 2026-12-16 from Warp's public pages. It is a secondary
source and may be incomplete. Check the primary sources (listed at the end) before you rely on a
detail. Field names are quoted exactly as they appear there.

Note: the owner called it the "Open Factory Standard". Warp's published name is the **Open Factory
Spec**. Same acronym, same thing.

## What it is

- A declarative, version-controlled format that describes a software factory "independent of the
  infrastructure that runs it". MIT-licensed. Version `v0.2.0` (announced 2026-12-10). Warp
  maintains it for now.
- The factory definition is kept separate from the runtime. A runtime "interprets factory.yaml and
  its supporting files, orchestrates agents and workflows, provisions execution environments,
  enforces permissions and quality gates, and measures factory performance."
- The aim is the same as infrastructure as code: version the factory, change it by PR, roll it
  back, reproduce it, and measure which configuration changes help.
- `SPEC.md` and JSON Schema 2020-12 files under `schemas/` are normative. Unknown keys are
  rejected unless prefixed `x-` (for example `x-warp: {...}`). Every tree declares
  `schemaVersion: "0.2.0"`.
- Warp's own runtime uses "a separate runtime schema version", so Warp's product docs show one
  implementation of the ideas. The GitHub spec is the portable format.

## Layout

```
factory.yaml                                    # required, exactly one
stages/<name>.md                                # stage prompts referenced by the blueprint
workers/<name>/worker.md                        # worker (agent) definitions
workers/<name>/skills/**                        # worker-scoped skills
skills/**                                       # factory-wide skills (SKILL.md convention)
automations/<name>/automation.md                # event and schedule triggers
runners/<name>.yaml                             # sandboxes
webhooks/<name>.yaml                            # custom inbound webhooks
scorers/<slug>/scorer.md                        # LLM-as-a-judge evaluators
benchmarks/<suite-slug>/suite.yaml              # benchmark suite
benchmarks/<suite-slug>/tasks/<task-slug>.yaml  # benchmark tasks
```

`worker.md`, `automation.md` and `scorer.md` are YAML frontmatter plus a Markdown body (system
prompt, run prompt, scoring rubric). Everything else is YAML.

## factory.yaml

Required: `schemaVersion`, `name`, `repositories`, `workerDefaults`. Optional: `description`,
`codeForges`, `secrets` (names only), `mcpServers`, `hooks`, `integrations`, `scorerDefaults`,
`networkPolicy`, `blueprint`.

```yaml
schemaVersion: "0.2.0"
name: acme-engineering
codeForges:
  - github
repositories:
  - owner: acme-eng
    name: storefront
secrets:
  - NPM_READ_TOKEN
integrations:
  - type: slack
  - type: linear
workerDefaults:
  model: claude-sonnet-4-6
  runner: linux-standard
scorerDefaults:
  model: claude-haiku-4-5
```

Settings inherit `workerDefaults` -> `worker.md` -> `automation.md`. Lists and maps are replaced,
not merged.

## Workers

- Exactly one **foreman** (`workerRole: foreman`) orchestrates. Example roles: foreman, triage,
  spec, implement, review, verification, custom.
- `spawnableBy` limits who may start a worker (omitted: foreman only).
- A worker names a `harness` (for example `type: claude-code`, `model`, `reasoningLevel`) and a
  `runner` (sandbox: OS, `instanceShape`, setup commands, Docker image on Linux).
- Shared components: `extends: warp/core/task-worker@^1` with `params`.

## How work enters

- Mention the foreman in Slack, Teams, Linear, Jira or GitHub issues, or trigger implicitly (a
  label or tag).
- **Automations** have `triggers` with `provider`, `event`, optional `filter`, for example
  `provider: github`, `event: issue_labeled`, `filter: { labels: { in: [factory-ready] } }`.
  Schedules use `provider: schedule`, `event: cron_fired`.
- A Factory API, SDKs and a Factory MCP let a local agent push work in or pull it down.
- A **work item** is one request (issue, thread, PR, scheduled job, MCP task). It keeps its
  identity from intake to handoff. Warp recommends one coherent work item per request; large
  multi-repo programs work better as several work items.

## Decomposition and routing: blueprints

Without a blueprint, workers decide dynamically. A `blueprint` makes stages explicit. Stages are
leaves with a `prompt`, nested scopes, or imported scopes. Transitions are natural-language `when`
conditions, first match wins.

```yaml
blueprint:
  worker: foreman
  start:
    to: triage
  stages:
    triage:
      worker: task-worker
      prompt: Research and assess the scope of the incoming task.
      to:
        - stage: spec
          when: A spec is needed, or the requester asked for one.
        - stage: implement
          when: Well-defined single-service change, no spec needed.
```

A shared blueprint (`blueprint.extends: warp/core@^1`) covers research, triage, planning,
implementation, security checks and review.

## Verification and gates

- Default lifecycle: Intake -> Triage -> Planning -> Building -> Reviewing (loops to Building) ->
  Human handoff -> Complete or Cancelled.
- Building opens a PR with test and visual evidence. The Reviewing verdict is advisory.
- **Hooks** are deterministic guardrails at factory, default or worker level. The strictest
  verdict wins (`deny` > `ask` > `allow`). A runtime that cannot enforce declared hooks must
  reject the run.
- **Gates** on a stage (`when`, `prompt`, `outputs`) pause until a human answers, for example a
  `schema_signoff` gate expecting `approved` or `revise`. Warp's default pause points: spec
  approval, answering questions (the foreman asks instead of guessing), and merging.

## Merge

Workflow policy does not grant merge access; repository permissions and branch protection do. A
work item completes after the PR lands, not at handoff.

## Measurement

- **Scorers**: LLM-as-a-judge on `workers`, `stages` or a whole task, with labelled scores, a
  `passingScore` and a `samplingRate`.
- **Benchmarks**: suites of tasks pinned to commit SHAs, with `configurations` that vary model or
  harness, to compare factory changes.
- Warp's "observer" agents score sampled runs and open PRs against the code or the factory
  definition. Nothing is adopted automatically.
- Warp metrics: spend, efficiency, PR productivity, autonomy, adoption.

## Scale Warp designs for

Engineering organisations (sales pages target 10+ engineers). Warp reports "tens of thousands of
PRs" merged through factories, about 30% of its own tasks. Sizing rule: one factory per product
(repos that ship together); specialise with workers and skills, not more factories.

## Primary sources

- https://www.warp.dev/open-source/open-factory-spec
- https://github.com/warpdotdev/open-factory-spec (README, `SPEC.md`, `docs/`)
- https://www.warp.dev/blog/introducing-the-open-factory-spec-an-open-specification-for-software-factories
- https://warp.dev/blog/open-infrastructure-for-building-a-software-factory
- https://docs.warp.dev/factories.md
- https://docs.warp.dev/factories/how-factories-work.md
