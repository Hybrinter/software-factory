# Brief: Make landing: auto take effect

Request #83. Kind: feature.

The gate will count each target's consecutive clean acceptances and, when the trunk's contract says `landing: auto` and the count is at least ten, merge a green feature or refactor acceptance without your approval. In every other case it waits as today: `landing: approve`, an analysis, a count under ten, or a record it could not read. Changed in this revision: under `landing: auto` the gate reports `factory/gate` as success on an acceptance pull request only when it is about to merge it (the record is earned, or an owner approved the head commit). Otherwise it reports `action_required` with the reason in the check's title, so the relaxed ruleset cannot be used to merge by hand. The evidence report is still written, and the daemon still tells you it is ready; `daemon-landing` needs no code for that, because the gate's verdict stays green and only the reported check is held. Under `landing: approve` the check is reported exactly as today. The evidence report states which case applied and the count; the weekly report gets a per-target table; `factory rulesets` drops the owner-review rule on the trunk only when the trunk's contract on GitHub says `auto`, and still needs `GH_OWNER_TOKEN`.

The records needed do not exist yet. Today only a merged acceptance and a `problem` tick are written down; a rejected acceptance, a revert and an owner-filed `escaped` issue are recorded nowhere. Proposal, built here: at every acceptance decision the gate looks at GitHub (closed acceptance pull requests, `escaped` issues, ticked samples) and at the trunk's history (revert commits), and appends one `kind: landing` entry per new event to its own `gate-records.jsonl`. The count is the number of merged acceptances after the newest such entry. Four of the six component pull requests (`gate.py`, `service.py`, `evidence.py`, `rulesets.py`) are `needs: [owner]` and will wait for your review. Not built: any change to `factory.yaml`, `.factory/`, `CODEOWNERS`, `ops/` or the design document, and no refresh of the record between acceptances. To stay within eight rows, the new row A9 replaces A2 (the truth table of the pure rule); A4 and A9 cover the same cases through the gate itself.

## Acceptance

Each row is something that will be true when the work is done. Approving this pull request approves the rows, their numbers and the checks that encode them. The last column is what a second model, shown only the check's code, says the check asserts.

| ID | Statement | Kind | Threshold and where it comes from | What the check asserts |
| --- | --- | --- | --- | --- |
| A1 | The count of clean acceptances is the number of merged acceptances after the newest rejection, revert, escaped issue or problem sample. Ten with no such event after them is earned; nine is not; each of the four kinds of event, placed after ten acceptances, returns the count to 0; and two more acceptances after it make the count 2. | exact | exact: counts 10, 9, 0 and 2; earned at 10 and above only (the request (ten; one event starts the count again)) | standing() on synthetic acceptance lists gives clean 9/10/11 with earned False/True/True (unmerged entry uncounted), clean 0 after each of four reset events and 2 after two more, unearned; multi-reset case gives clean 2, reset event "escaped"; events equal LANDING_RESETS. |
| A3 | GateService.observe appends exactly one landing entry for each of: an acceptance pull request closed without merging, a revert commit on the trunk, an escaped issue, and a problem tick in a merged acceptance pull request. A second call on the same GitHub and git state appends none. An escaped issue that names only a pull request recorded for another target on the same repository is not counted. | exact | exact: 4 entries on the first call, 0 on the second, 0 for the other target's issue (the request (say what to record); the attribution rule is a default chosen here) | With stubbed pulls/issues and a revert commit, first observe() adds 4 landing entries, second adds 0; stored keys are rejected #10, problem #11:#42, escaped #20, reverted sha; none for #21; checks repo, target, timestamps, slugs alpha/None. |
| A4 | On a green, unapproved acceptance of a feature, GateService.handle calls merge once when the trunk's contract says landing: auto and the records hold 10 clean acceptances. It calls merge 0 times when the records hold 9, when the contract says landing: approve, when the plan is an analysis, and when observe raises. Each record it appends carries the landing dictionary with the count. | exact | exact: 1 merge call in the first case, 0 in each of the other four (the request) | gate.handle(200) with stubbed green decision calls merge once for auto contract with 10 seeded acceptances, zero times for 9, approve, analysis, or observe error; PR records' landing has expected clean, mode, alone, and error case has truthy error. |
| A5 | The evidence report, given a landing dictionary with mode auto, holds the sentence for its case with the numbers: lands without your approval with '12 consecutive clean acceptances (10 needed)', or '7 clean acceptances out of the 10 needed' and waits. With mode approve, or no dictionary, the report is byte-identical to the one written without the argument. | exact | exact text as in Interfaces; byte-identical under approve (the request (says it landed without me and on what record; n of ten; approve unchanged)) | evidence.report output with landing=None or approve mode (clean 12) equals the no-landing baseline; auto alone (12 of 10) contains an exact Landing sentence and lacks the approval phrase; auto waiting (7 of 10) contains its sentence plus approval sentence. |
| A6 | The weekly report has a Landing section with one row per target giving its consecutive clean acceptances and 'earned' or 'not yet: 10 needed'. For two targets with 12 and 7 clean acceptances, measure gives clean 12, earned True and clean 7, earned False. | exact | exact rows and numbers (the request) | With 12 alpha and 7 beta merged green acceptances, report.measure's landing equals alpha clean 12 earned True, beta clean 7 earned False, needed 10; weekly text's Landing section has header row and exactly two data rows matching those. |
| A7 | rulesets.definitions with landing auto gives a trunk ruleset with 0 required approvals and no code-owner review, and is otherwise equal to the default: no bypass actor, the same required factory/gate check, the same feature ruleset. With the default or landing approve it equals today's result. trunk_landing returns auto only when the contract fetched at the trunk ref says so, and approve for a missing file, an invalid contract or a contract that says approve. | exact | exact (the request (relaxed only when the trunk's contract says auto)) | definitions(TARGET, 42) default and landing="approve" equal DEFAULT_RULESETS; "auto" differs only in trunk pull_request (approvals == 0, code-owner review False); trunk_landing returns "auto" when the trunk-ref contract says auto, "approve" for approve, 404, or version 999. |
| A8 | When an acceptance pull request has merged and no owner approved its head commit, the daemon marks the request done, records 0 gate2 touches and tells the owner it landed without approval. When an owner approved that commit, 1 gate2 touch is recorded and the message is today's. | exact | exact: 0 gate2 touches unapproved, 1 approved (the request (needed for the brief only); existing behaviour for the approved case) | daemon.landed on a merged pull for request 7 with PR 105 gives state R_DONE and closed issue both ways; unapproved has 0 gate2 touches and a "without your approval" 1-action message, approved has 1 gate2 touch and 2-action message. |
| A9 | On a green acceptance pull request, GateService.handle reports factory/gate exactly once, with these conclusions. Trunk contract landing: auto: (1) feature, 10 clean, not approved: success; (2) feature, 9 clean, not approved: action_required, title 'review: 9 clean acceptances out of the 10 needed; waiting for the owner's approval'; (3) analysis, 10 clean, not approved: action_required, title 'review: an analysis never lands automatically; waiting for the owner's approval'; (4) observe raises, not approved: action_required, title 'review: the landing record could not be read; waiting for the owner's approval'; (5) feature with 9 clean, and analysis, each approved on the head commit: success. Trunk contract landing: approve: (6) feature, 9 clean, not approved: success with the title 'green: <the verdict's title>', as today. In cases 2, 3 and 4 the evidence report is still written once (write_report is called) and the verdict handle returns has state GREEN, which is what makes the daemon tell the owner the report is ready. | exact | exact: success in cases 1, 5 and 6; action_required with the exact title in cases 2, 3 and 4; 1 report_check call and 1 write_report call per case (the owner's comment on the first draft; the titles are a default chosen here) | With decide stubbed GREEN, handle(50) reports exactly one check with CHECK_NAME and head sha, one report, GREEN verdict; auto-mode conclusion is success or action_required with specific review titles across six cases; approve-mode with 9 clean gives success, title "green: Acceptance of cube". |

## Questions, and the defaults taken

The plan below assumes each default. Reply on this pull request to change one.

1. Which reverts start the count again? Options: Any commit on the trunk that says 'This reverts commit ...'; Only a revert of an accepted feature's merge commit or head. **Default taken: Any commit on the trunk that says 'This reverts commit ...'.**
2. Several targets share one GitHub repository. Which target does an `escaped` issue count against? Options: The target whose pull request it names by number; every target on the repository if it names none; Every target on the repository, always. **Default taken: The target whose pull request it names by number; every target on the repository if it names none.**
3. Does history from before this feature count? Options: Yes: past acceptances in the gate's records count, and past rejections, reverts and escaped issues found on GitHub and in git are placed at their own dates; No: every target starts from 0 when this lands. **Default taken: Yes: past acceptances in the gate's records count, and past rejections, reverts and escaped issues found on GitHub and in git are placed at their own dates.**
4. Does an accepted analysis count as one of the ten? Options: Yes: every acceptance you approved counts; past gate records do not say what kind each was; No: only features and refactors, counted from now on. **Default taken: Yes: every acceptance you approved counts; past gate records do not say what kind each was.**
5. The plan may hold eight rows and you asked for one more. Which row gives way? Options: Drop A2 (the table of the pure rule lands_without_owner); A4 and A9 test the same cases through the gate; Keep A2 and fold the check's conclusion into A4, rewriting A4's check. **Default taken: Drop A2 (the table of the pure rule lands_without_owner); A4 and A9 test the same cases through the gate.**

## Assumptions

- A rejection is an acceptance pull request closed without merging. A brief sent back for revision, or a gate that fails the finished feature, is not a rejection.
- A `problem` tick starts the count again from the moment the gate first sees it, not from the date of the pull request it is on. A tick older than this feature therefore restarts the count once.
- After an automatic landing you can still tick `problem` on the landed pull request; the gate reads it at the next acceptance decision. The daemon opens its `escaped` issue only for ticks present when it sees the merge, as today.
- The record is refreshed at each acceptance decision only. The weekly report shows the count as of the gate's last look.
- Under `landing: approve` the gate still observes and records events, so the count is ready when you switch. Merging, the check, the evidence report and the messages to you are unchanged.
- The `landing` value is read from the trunk (the pull request's base), never from the feature branch.
- The weekly report says `earned` from the record alone; it does not read the contract, so it does not say whether `landing: auto` is switched on.
- If the gate cannot observe (GitHub unreachable, missing permission), nothing lands without you and, under `landing: auto`, the check is held.
- `factory init` also calls `rulesets.apply`; a repository with no contract on its trunk gets the owner-review rule as today.
- A held check changes only what is reported to GitHub (conclusion, title, summary). The gate's verdict and its record stay `green`, so the daemon's existing message ('the evidence report is on #n: approve it to land') is sent unchanged and `acceptance_step` needs no code.
- Under `landing: auto` the check's conclusion does not depend on `--no-merge`: an approved or earned acceptance is reported as success even when the gate was told not to merge.
- Under `landing: auto`, your approval of the head commit releases the check for any kind, including an analysis, and the gate then merges as today.
- A failed or pending acceptance verdict is reported as today under either mode; only a green one can be held.

## Interfaces

All times are strings that `time.strptime(text, "%Y-%m-%dT%H:%M:%S%z")` reads (the gate's own format, GitHub's `...Z`, git's `%cI`).

### `src/factory/gate.py` (component `track-record`)

```python
LANDING_NEEDED = 10
LANDING_RESETS = ("rejected", "reverted", "escaped", "problem")

@dataclass(frozen=True)
class Standing:
    clean: int                 # merged acceptances after the newest reset
    needed: int = LANDING_NEEDED
    reset: dict | None = None  # the newest reset entry, or None
    @property
    def earned(self) -> bool   # clean >= needed

def standing(records: list[dict], target: str | None = None, needed: int = LANDING_NEEDED) -> Standing
def lands_without_owner(landing: str, plan_kind: str, record: Standing) -> bool
```

`standing` reads gate-record dictionaries and never raises. With `target` given, only entries whose `"target"` equals it are read.
- An acceptance is an entry with `kind == "acceptance"`, `merged is True`, `state == "green"`. Several entries with the same `pr` count once, at the earliest time.
- A reset is an entry with `kind == "landing"` and `event` in `LANDING_RESETS`.
- Entries are ordered by `at`. `clean` is the number of acceptances strictly later than the newest reset (all of them if there is none). At equal times the reset is the later one. An acceptance whose `at` is missing or unreadable is not counted; a reset whose `at` is missing or unreadable is the newest, so `clean == 0`.

`lands_without_owner` is True only when `landing == "auto"`, `plan_kind in ("feature", "refactor")` and `record.earned`.

### Landing entries in `gate-records.jsonl`

`{"at": <when it happened>, "seen": <when the gate saw it>, "repo": ..., "target": ..., "kind": "landing", "event": "rejected"|"reverted"|"escaped"|"problem", "ref": str, "slug": str | None}`

### `src/factory/service.py` (component `gate-landing`)

```python
def GateService.observe(self) -> list[dict]
```
Appends (with `self.append`) one landing entry for each event below that has no entry with the same `event` and `ref` in `self.records()`, and returns the entries it appended. It reads only `self.github.pages(path)` with exactly the two paths `/pulls?state=closed&base=<trunk>` and `/issues?state=all&labels=escaped`, the git repository `self.mirror`, `self.config` and the records file under `self.state`. A GitHub or git error is raised to the caller, with nothing appended.
- `rejected`: a listed pull request with `base.ref` equal to the trunk, `self.config.slug_of(head.ref)` not None and `merged_at` None. `ref` is `"#<number>"`, `at` its `closed_at`, `slug` the slug.
- `problem`: a listed pull request of the same shape with `merged_at` set, for each sample that `evidence.sample_answers(body)` gives as `problem`. `ref` is `"#<acceptance>:#<sampled>"`, `at` the time of observation.
- `escaped`: a listed issue without a `pull_request` key. Let N be every number written `#<digits>` in its title and body. It counts for this target if N holds the `pr` of an entry of this target, or if N holds no `pr` of any entry of this repository under another target. `ref` is `"#<number>"`, `at` its `created_at`, `slug` None.
- `reverted`: a commit reachable from `refs/heads/<trunk>` in `self.mirror` whose message contains `This reverts commit ` followed by 7 to 40 hex digits. `ref` is the reverting commit's full id, `at` its committer date (`%cI`), `slug` None.

`GateService.handle(number, merge=True)` keeps its signature and its collaborators: `self.github.pull`, `self.decide(pull) -> (target, verdict, head, approved)`, `self.github.report_check(name, sha, conclusion, title, summary)`, `self.write_report`, `self.record`, `self.github.merge(number, head) -> (bool, str)`. For any pull request that is not an acceptance, and for an acceptance whose verdict is pending, nothing changes. For an acceptance pull request whose verdict is not pending it now does this, in this order:
1. calls `self.observe()`; an exception is caught and kept as text;
2. reads `landing` from the contract at `refs/heads/<base ref>` in `self.mirror` (`"approve"` if missing or invalid) and the plan's kind from the head commit (`"analysis"` if unreadable);
3. builds `{"mode": landing, "alone": bool, "clean": int, "needed": int, "reset": dict | None, "hold": str | None}`, plus `"error": str` when step 1 failed. `alone` is True only when the verdict is green, step 1 did not fail and `lands_without_owner(...)` is True on `standing(self.records())`. `hold` is None unless the mode is `auto`, the verdict is green, `approved` is False and `alone` is False; then it is the first of these that applies:
   - the plan is an analysis: `an analysis never lands automatically; waiting for the owner's approval`
   - step 1 failed: `the landing record could not be read; waiting for the owner's approval`
   - otherwise: `{clean} clean acceptances out of the {needed} needed; waiting for the owner's approval`
4. reports the check once with `self.github.report_check(CHECK_NAME, head, conclusion, title, summary)`. With `hold` None the three arguments are today's: `CONCLUSIONS[verdict.state]`, `f"{verdict.state.value}: {verdict.title}"`, `verdict.markdown()`. With `hold` set, the conclusion is `"action_required"`, the title is `f"review: {hold}"`, and the summary is `hold`, a blank line, then `verdict.markdown()`. The verdict itself is not changed: `handle` still returns it with `state is State.GREEN`, and the records keep `"state": "green"`. The daemon reads that state, so it tells the owner the evidence report is ready exactly as today;
5. writes the evidence report as today, passing the dictionary to `evidence.report(landing=...)` through `write_report`. It is written in every case of step 3, held or not;
6. merges when the verdict is green, `merge` is True and (`approved` or `alone`); otherwise leaves the pull request open;
7. writes the dictionary under `"landing"` in each record it appends for this pull request.

The conclusion does not depend on the `merge` argument. Under mode `approve` the check is `success` on a green unapproved acceptance, as today.

### `src/factory/evidence.py` (component `evidence-landing`)

`report(..., archive: str | None = None, landing: dict | None = None) -> str`. With `landing` None or `landing["mode"] != "auto"` the text is byte-identical to today's. Keys other than those named here are ignored (`hold` may be absent). With mode `auto`, one paragraph follows the opening paragraphs, the first of these that applies:
- `alone` true: the sentence "Approving this pull request accepts the ...; the gate then merges it." is left out, and the paragraph is ``**Landing.** The gate lands this without your approval: the contract on the trunk says `landing: auto`, and the record is {clean} consecutive clean acceptances ({needed} needed).``
- `plan.kind == "analysis"`: `**Landing.** An analysis never lands automatically; this waits for your approval.`
- `error` present: `**Landing.** The gate could not read the landing record ({error}), so this waits for your approval.`
- `clean < needed`: ``**Landing.** The contract on the trunk says `landing: auto`, but the record is {clean} clean acceptances out of the {needed} needed, so this waits for your approval.`` With a `reset`, followed by ` The count last started again at {at}: {event} ({ref}).`
- otherwise: `**Landing.** The record is {clean} consecutive clean acceptances ({needed} needed), but not every condition for acceptance holds, so nothing lands.`

### `src/factory/rulesets.py` (component `rulesets-landing`)

```python
def definitions(target: RepoConfig, gate_app_id: int, landing: str = "approve") -> list[dict]
def trunk_landing(target: RepoConfig, client) -> str
def apply(target: RepoConfig, owner_token: str) -> list[str]   # signature unchanged
```
`definitions` with `landing == "auto"` differs from today's result only in the trunk ruleset's `pull_request` parameters: `required_approving_review_count` 0 and `require_code_owner_review`, `dismiss_stale_reviews_on_push`, `require_last_push_approval` False. Any other value gives today's result.
`trunk_landing` calls `client.request("GET", "/contents/.factory/repo.yaml?ref=<trunk>")` once and returns `"auto"` only when the status is 200, the base64 `content` parses with `load_contract` and its `landing` is `auto`. Every other outcome returns `"approve"`; it never raises for a bad answer.
`apply` reads `trunk_landing` with the owner's client, applies `definitions(..., landing)`, and adds a last line: `landing: auto on <trunk>: the trunk ruleset does not require the owner's review` or `landing: approve on <trunk>: the trunk ruleset requires the owner's review`. `factory rulesets --target T` is unchanged: without `GH_OWNER_TOKEN` it prints why and exits 1.

### `src/factory/report.py` (component `weekly-landing`)

`measure(...)` gains the key `"landing"`: `{target: {"clean": int, "needed": int, "earned": bool}}` for every name in `targets`, from `gate.standing(records, target)` over all the records given, not only the week's. `weekly(...)` gains a section headed `### Landing` with the table header `| Target | Consecutive clean acceptances | Automatic landing |` and one row per target: ``| `fix` | 12 | earned |`` or ``| `fix` | 7 | not yet: 10 needed |``.

### `src/factory/landing.py` (component `daemon-landing`)

`LandingSteps.landed(request, pull)` keeps its signature. It asks `hub.approved(request.acceptance_pr, pull["head"], target.owners)`. If True, nothing changes. If False, it records no `gate2` touch, and the message to the owner is ``Landed on `<trunk>` by #<n> without your approval (`landing: auto`). It took <k> action(s) from you: <kinds>.`` Everything else (samples, closing the request, state `done`) is as today. `acceptance_step` is not changed: a held check comes with a green, unmerged verdict, which it already answers by telling the owner the evidence report is on the pull request.

### For the check author

`tests/conftest.py` gives the `fx` fixture (a git repository with a contract on `trunk`; `fx.commit(branch, parent, files, message)`; `fx.repo` is a `factory.git.Repo`), and `tests/fakes.py` gives `World`, `FakeHub` and `TARGET` (name `fix`, trunk `trunk`, feature prefix `feat/`). A `GateService` can be made without GitHub as `GateService.__new__(GateService)` with `config`, `state` (a directory), `mirror`, `runners = []` and `github` set by hand, and `decide`, `observe` or `write_report` replaced on the instance. `State` and `Verdict` are in `factory.gate`; `CHECK_NAME` and `CONCLUSIONS` in `factory.service`.

## Blast radius

- Deleted or rewritten: nothing
- New dependencies: nothing
- Existing tests that will change: nothing

No protected file changes: `factory.yaml`, `.factory/repo.yaml` (stays `landing: approve`), `CODEOWNERS`, `ops/` and `docs/council/` are untouched. `gate.py`, `service.py`, `evidence.py` and `rulesets.py` are `needs: [owner]` in this repository's contract, so those four component pull requests wait for your review; `report.py` and `landing.py` merge on the checks. `gate-records.jsonl` gains entries of `kind: landing` and a `landing` key on acceptance records; existing readers skip both. The gate App must be able to list closed pull requests and issues; if it cannot, the gate says so in the evidence report, holds the check and waits for approval. A relaxed trunk ruleset removes GitHub's own owner-review rule for every pull request into the trunk. For acceptance pull requests the `factory/gate` check now stands in for it: under `landing: auto` it is `success` only when the record is earned or an owner approved the head commit, so nobody with write access can merge an analysis or a 7-of-10 feature by hand. Other pull requests into the trunk (owner changes) rest on the gate's existing rule, which reports `action_required` until you approve the exact commit. Two things remain open. A `success` check stays on a commit: if the gate reports success and GitHub then refuses the merge, the check stays green on that commit, which was earned or approved when it was reported. Row A2 of the first draft (the 12-case table of `lands_without_owner`) is dropped to keep eight rows; its check file `tests/acceptance/test_a2_landing_rule.py`, if already written, should be removed or kept as an ordinary test, and A4 and A9 cover those cases through the gate. If the contract says `auto` but the ruleset is not relaxed, GitHub refuses the merge and the pull request waits for you as today.

## Components

| Name | What it is | Paths | Rows | Depends on |
| --- | --- | --- | --- | --- |
| track-record | The counting rule and the rule for landing without the owner, as pure functions over gate records. | `src/factory/gate.py` | A1 | nothing |
| evidence-landing | The evidence report says whether the feature lands without the owner and on what record. | `src/factory/evidence.py` | A5 | nothing |
| gate-landing | The gate records rejections, reverts, escaped issues and problem ticks, merges an earned acceptance without approval, and under landing: auto holds the factory/gate check on every acceptance it is not about to merge. | `src/factory/service.py` | A3, A4, A9 | track-record, evidence-landing |
| rulesets-landing | factory rulesets drops the trunk's owner-review rule only when the trunk's contract says landing: auto. | `src/factory/rulesets.py` | A7 | nothing |
| weekly-landing | The weekly report shows each target's clean count and whether it has earned automatic landing. | `src/factory/report.py` | A6 | track-record |
| daemon-landing | The daemon closes a request that landed without approval and does not count it as an owner touch. | `src/factory/landing.py` | A8 | nothing |
