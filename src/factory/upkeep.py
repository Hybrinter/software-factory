"""What the daemon does when no request can move (design sections 2.4.1, 2.6.4 and 2.9).

- **Owner changes.** A pull request into a trunk that is not a finished feature is a
  change the owner makes directly, such as a contract or the factory's own code. The
  daemon has the gate look at it when it appears and again when the owner approves it.
- **The nightly stage.** Once a day the gate runs the checks marked `stage: nightly` on
  each trunk and open feature branch and audits the trunk's checks. A check that fails
  gets one issue, which is closed when the check passes again.
- **The weekly report.** One comment a week on a pinned issue, built from the daemon's
  own records.

None of this needs a model.
"""

from __future__ import annotations

import datetime
import json
import time

from factory import report
from factory import store as st
from factory.service import Kind, classify

NIGHTLY_LABEL = "nightly-failed"


def week_of(moment: float) -> str:
    """The ISO week a moment falls in, as `2026-W51`."""
    year, week, _day = datetime.date.fromtimestamp(moment).isocalendar()
    return f"{year}-W{week:02d}"


def week_bounds(key: str) -> tuple[float, float]:
    """The start and end of an ISO week, in local time."""
    year, week = key.split("-W")
    monday = datetime.date.fromisocalendar(int(year), int(week), 1)
    start = time.mktime(monday.timetuple())
    return start, time.mktime((monday + datetime.timedelta(days=7)).timetuple())


class UpkeepSteps:
    """Mixed into the daemon."""

    def upkeep(self) -> bool:
        return (self.guarded("owner changes", self.owner_changes)
                or self.guarded("the weekly report", self.weekly_step)
                or self.guarded("the nightly stage", self.nightly_step))

    def by_repository(self) -> dict[str, list]:
        found: dict[str, list] = {}
        for target in self.config.targets.values():
            found.setdefault(target.repo, []).append(target)
        return found

    # -- changes the owner makes directly ---------------------------------------------
    def owner_changes(self) -> bool:
        """Have the gate judge pull requests into a trunk that no request stands
        behind. It is asked once for each commit, and once more when an owner approves
        that commit: without the approval it only says what is needed, with it the gate
        runs the checks and merges."""
        if time.monotonic() - getattr(self, "_owner_polled", -1e9) < self.poll_seconds:
            return False
        self._owner_polled = time.monotonic()
        moved = False
        for targets in self.by_repository().values():
            hub = self.sides(targets[0])[1]
            for pull in hub.open_pulls():
                target = next((t for t in targets if t.trunk == pull["base"]), None)
                if target is None or classify(target, pull["base"], pull["head"],
                                              pull["same_repo"]).kind is not Kind.OWNER:
                    continue
                if pull["head"].startswith(target.work_prefix) \
                        and pull["head"].endswith("/design"):
                    continue  # a staged request stands behind it
                key = f"owner-pr:{target.name}:{pull['number']}"
                approved = hub.approved(pull["number"], pull["sha"], target.owners)
                mark = f"{pull['sha']}:{int(bool(approved))}"
                if self.store.mark(key) == mark:
                    continue
                verdict = self._gate(target, pull["number"])
                state = verdict.get("state")
                if state not in ("green", "failed", "review"):
                    continue  # the gate could not decide; it is asked again
                self.store.set_mark(key, mark)
                reasons = "; ".join(str(r) for r in (verdict.get("reasons") or [])
                                    + (verdict.get("review_reasons") or []))[:300]
                self._log(f"{time.strftime('%H:%M:%S')} {target.name}: owner change "
                          f"#{pull['number']}: {state}"
                          + (" and merged" if verdict.get("merged") else "") + f". {reasons}")
                self.store.event(target.name, None, None, f"owner change #{pull['number']}: "
                                 f"{state}{' and merged' if verdict.get('merged') else ''}")
                if verdict.get("merged"):
                    workshop = self.sides(target)[0]
                    if pull["head"].startswith(f"{target.work_prefix}owner-"):
                        workshop.delete(pull["head"])  # the copy `factory propose` pushed
                    self.refresh_target(target, force=True)
                moved = True
        return moved

    # -- the nightly stage --------------------------------------------------------------
    def nightly_step(self) -> bool:
        now = time.localtime()
        today = time.strftime("%Y-%m-%d", now)
        if now.tm_hour < self.config.nightly_hour or self.store.mark("nightly:last") == today:
            return False
        for target in self.config.targets.values():
            slugs = [r.slug for r in self.store.requests(
                (st.R_BUILDING, st.R_SYNC, st.R_ACCEPTANCE))
                if r.target == target.name and r.kind != "staged"]
            self._log(f"{time.strftime('%H:%M:%S')} {target.name}: the nightly stage")
            found = self._nightly(target, slugs)
            self.record_nightly(target, found)
        self.store.set_mark("nightly:last", today)
        return True

    def record_nightly(self, target, found: dict) -> None:
        """Open an issue for each nightly check that fails, and close it when the check
        passes again. One issue per check and branch, however many nights it fails."""
        if found.get("state") == "error":
            self.store.incident("error", f"nightly on {target.name}: "
                                + "; ".join(str(r) for r in found.get("reasons") or [])[:500])
            return
        hub = self.sides(target)[1]
        results = []
        for branch in found.get("branches") or []:
            if branch.get("problem"):
                results.append((f"{branch['branch']}:contract", False, branch["problem"],
                                branch))
            for check in branch.get("checks") or []:
                results.append((f"{branch['branch']}:{check['id']}", check["passed"],
                                check.get("tail") or "", branch))
        doctor = found.get("doctor")
        if doctor is not None:
            trouble = "\n".join([*doctor.get("problems", []),
                                 *(f"`{c}` is flagged: it does not constrain the paths it "
                                   "claims to cover." for c in doctor.get("flagged", []))])
            results.append((f"{target.trunk}:doctor", not trouble, trouble,
                            {"branch": target.trunk, "commit": ""}))
        for name, passed, tail, branch in results:
            key = f"nightly-issue:{target.name}:{name}"
            open_note = self.store.mark(key)
            what = name.split(":", 1)[1]
            self.store.event(target.name, None, None,
                             f"nightly {name}: {'pass' if passed else 'FAIL'}")
            if not passed and open_note is None:
                title = f"Nightly: `{what}` fails on `{branch['branch']}` ({target.name})"
                body = (f"The nightly stage found a failure on `{branch['branch']}`"
                        + (f" at `{branch['commit'][:10]}`" if branch.get("commit") else "")
                        + f".\n\n```\n{tail[-2500:]}\n```\n\nThis issue is closed by the "
                        "factory when the check passes again.")
                if self.scanner.scan(body, "a nightly result"):
                    body = "The nightly stage found a failure. Its output is not shown."
                with self.store.atomic():
                    marker = self.store.queue(target.name, "issue", None, body, title=title,
                                              labels=[NIGHTLY_LABEL])
                    self.store.set_mark(key, marker)
            elif passed and open_note is not None:
                number = hub.find_issue(open_note, NIGHTLY_LABEL)
                with self.store.atomic():
                    if number:
                        self.store.queue(target.name, "comment", number,
                                         f"`{what}` passes again on `{branch['branch']}`.")
                        self.store.queue(target.name, "close", number)
                    self.store.set_mark(key, None)

    # -- the weekly report --------------------------------------------------------------
    def weekly_step(self) -> bool:
        """Post last week's report once the week is over. The first time the daemon
        runs there is no earlier week to report, so it only notes the current one."""
        current = week_of(time.time())
        last = self.store.mark("weekly:last")
        if last is None:
            self.store.set_mark("weekly:last", current)
            return False
        if last == current:
            return False
        previous = week_of(week_bounds(current)[0] - 86400)
        self.post_report(previous)
        self.store.set_mark("weekly:last", current)
        return True

    def report_issue(self, target) -> int | None:
        """The issue the weekly reports are posted on: found by its label, or opened
        and pinned. One per repository."""
        hub = self.sides(target)[1]
        key = f"report-issue:{target.repo}"
        known = self.store.mark(key)
        if known and (hub.issue(int(known)) or {}).get("state") == "open":
            return int(known)
        number = hub.find_issue(report.ISSUE_MARKER, self.config.report_label)
        if number is None or (hub.issue(number) or {}).get("state") != "open":
            number = hub.open_issue(report.ISSUE_TITLE, report.ISSUE_BODY,
                                    [self.config.report_label])
            if number:
                hub.pin(number)
        if number:
            self.store.set_mark(key, str(number))
        return number

    def post_report(self, week: str, until: float | None = None) -> dict[str, int]:
        """Queue one comment per repository with the report for `week`. Returns the
        issue each went to."""
        start, end = week_bounds(week)
        end = min(end, until) if until else end
        records = report.gate_records(self.state_root)
        posted = {}
        for repo, targets in self.by_repository().items():
            number = self.report_issue(targets[0])
            if not number:
                continue
            body = report.weekly(self.store, records, [t.name for t in targets], start, end,
                                 title=f"Week {week}" + (" so far" if until else ""))
            if self.scanner.scan(body, "the weekly report"):
                continue
            self.store.queue(targets[0].name, "comment", number, body)
            posted[repo] = number
            self._log(f"{time.strftime('%H:%M:%S')} the report for {week} goes to #{number}")
        self.store.event(None, None, None, f"weekly report for {week}: "
                         + json.dumps(posted))
        return posted
