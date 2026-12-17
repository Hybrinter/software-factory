"""Phase 3 exit test, on GitHub with real agents (design section 3).

    GH_OWNER_TOKEN=... uv run python ops/phase3/exit_test.py [--stamp MMDD-HHMM] [stage ...]

Stages, in order: intake, plan, gate1, decide, accept, report. With no stage named it
runs them all. A run is resumed by passing the stamp it printed; each stage picks up
from where GitHub and the daemon's records say things stand.

What is real: the three requests go in as issues from the form; the planner, the
acceptance author, the back-translation, the comparison, the builders, the reviewer and
the decision are models in containers; the gate and the rulesets decide what merges.

What this script does as the owner, with the owner's token: it files the three
requests, approves each brief (Gate 1), approves the decision, ticks one spot-check box
and approves each evidence report (Gate 2). It reads no diff. Those are the owner's
touches the design counts, and nothing else is approved by anyone.

What is planted: two prepared checks from `scenario.py`, written into the daemon's
draft between two of its steps. One misreads its row and goes in before the
back-translation, which must expose it. The other is wrong and goes in after the
comparison, standing for an error the comparison missed; a builder must report it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import scenario as sc  # noqa: E402

from factory import store as st  # noqa: E402
from factory.brief import brief_path, staged_path  # noqa: E402
from factory.config import load_config  # noqa: E402
from factory.daemon import make_daemon  # noqa: E402
from factory.github import App, Client  # noqa: E402
from factory.intake import REQUEST_LABEL  # noqa: E402
from factory.service import CHECK_NAME  # noqa: E402

RESULTS = Path(__file__).parent / "results"
ASKS = {ask.key: ask for ask in sc.REQUESTS}


class Live:
    def __init__(self, stamp: str) -> None:
        self.stamp = stamp
        self.config = load_config()
        self.daemon = make_daemon(self.config, log=lambda line: print(line, flush=True))
        self.store = self.daemon.store
        self.owner_token = os.environ["GH_OWNER_TOKEN"]
        self.gate_bot, self.agent_bot = App("gate").bot_login, App("agent").bot_login
        self.results: list[tuple[bool, str, str]] = []
        RESULTS.mkdir(exist_ok=True)
        self.record_path = RESULTS / f"{stamp}.json"
        self.record = json.loads(self.record_path.read_text()) if self.record_path.exists() \
            else {"stamp": stamp, "steps": [], "requests": {}, "planted": {}, "owner": []}

    # -- helpers ---------------------------------------------------------------------
    def save(self) -> None:
        self.record_path.write_text(json.dumps(self.record, indent=2) + "\n")

    def note(self, ok: bool, name: str, detail: str = "") -> bool:
        self.results.append((ok, name, detail))
        self.record["steps"].append({"ok": ok, "name": name, "detail": detail,
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        self.save()
        print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {detail[:400]}", flush=True)
        return ok

    def owner(self, target: str) -> Client:
        return Client(self.config.target(target).repo, self.owner_token)

    def as_owner(self, what: str, number: int) -> None:
        self.record["owner"].append({"what": what, "number": number,
                                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        self.save()

    def hub(self, target: str):
        return self.daemon.sides(self.config.target(target))[1]

    def workshop(self, target: str):
        return self.daemon.sides(self.config.target(target))[0]

    def request(self, key: str) -> st.RequestState | None:
        number = self.record["requests"].get(key)
        return self.store.request(ASKS[key].target, number) if number else None

    def events(self, slug: str) -> list[str]:
        return [e["text"] for e in self.store.events(5000) if e["slug"] == slug]

    def approve(self, key: str, number: int, what: str) -> bool:
        """The owner approves a pull request as it stands, without opening its diff."""
        status, data = self.owner(ASKS[key].target).request(
            "POST", f"/pulls/{number}/reviews", {"event": "APPROVE"})
        self.as_owner(f"approved {what}", number)
        return status == 200 or self.note(False, f"{key}: owner approval of {what}",
                                          str(data)[:200])

    def merged_by(self, key: str, number: int) -> str:
        pull = self.hub(ASKS[key].target).client.pull(number)
        return (pull.get("merged_by") or {}).get("login", "") if pull.get("merged") else ""

    def drive(self, limit: int = 400) -> None:
        """Let the daemon work until nothing can move, planting the faults on the way."""
        for _ in range(limit):
            self.plant()
            if not self.daemon.step():
                break
        for vendor in ("claude", "agy"):
            parked = self.store.parked(vendor)
            if parked:
                until = time.strftime("%H:%M", time.localtime(parked[0]))
                print(f"** {vendor} is parked until {until}: {parked[1]}. Run this stage again "
                      "after that.", flush=True)

    def plant(self) -> None:
        for fault in sc.FAULTS:
            request = self.request(fault.request)
            if fault.key in self.record["planted"] or request is None \
                    or request.state != st.R_DRAFTING:
                continue
            draft = self.daemon.draft(request)
            rows = draft.rows()
            if not rows:
                continue
            fits = [row for row in rows
                    if fault.must_mention in f"{row['statement']} {row['threshold']}"]
            row = rows[fault.row] if len(rows) > fault.row and rows[fault.row] in fits \
                else fits[0] if fits else None
            if row is None:
                self.record["planted"][fault.key] = {"row": None}
                self.note(False, f"fault '{fault.key}' could not be planted",
                          f"no row of the plan mentions {fault.must_mention}")
                continue
            name = row["id"]
            if fault.when == "written":
                ready = name in draft.checks and name not in draft.preflight \
                    and not draft.rounds.get(name)
            else:
                ready = all(r["id"] in draft.verdicts for r in rows)
            if not ready:
                continue
            original = draft.checks[name]
            draft.checks[name] = fault.text.format(row=name)
            draft.preflight.pop(name, None)
            draft.asserts.pop(name, None)  # it is back-translated again, truthfully
            draft.save()
            self.record["planted"][fault.key] = {
                "row": name, "final": row["final"], "statement": row["statement"],
                "threshold": row["threshold"], "replaced": original,
                "verdict_before": draft.verdicts.get(name)}
            self.save()
            print(f"** planted the '{fault.key}' check for row {name} of {request.slug}",
                  flush=True)

    # -- stage: intake -----------------------------------------------------------------
    def intake(self) -> None:
        repo_owner = self.owner("quadlab")
        repo_owner.request("POST", "/labels", {
            "name": REQUEST_LABEL, "color": "1d76db",
            "description": "A request for the factory, filed from the issue form"})
        for ask in sc.REQUESTS:
            if ask.key in self.record["requests"]:
                continue
            status, data = self.owner(ask.target).request("POST", "/issues", {
                "title": ask.title, "body": ask.body(), "labels": [REQUEST_LABEL]})
            if status != 201:
                self.note(False, f"{ask.key}: the request could not be filed", str(data)[:200])
                return
            self.record["requests"][ask.key] = data["number"]
            self.as_owner(f"filed the request '{ask.title}'", data["number"])
        if "stranger" not in self.record:
            # The same form, filed by someone who is not an owner: the agent App.
            status, data = self.hub("quadlab").client.request("POST", "/issues", {
                "title": "[phase 3 test] a request that is not from the owner",
                "body": ASKS["simpson"].body(), "labels": [REQUEST_LABEL]})
            self.record["stranger"] = data["number"] if status == 201 else None
            self.save()
        for _ in range(20):  # GitHub lists a new issue under its label a moment later
            self.daemon._polled = -1e9
            self.daemon.discover()
            if all(self.request(ask.key) for ask in sc.REQUESTS):
                break
            time.sleep(3)
        for ask in sc.REQUESTS:
            request = self.request(ask.key)
            self.note(request is not None and request.kind == ask.kind,
                      f"{ask.key}: the owner's issue is taken on as a request",
                      f"#{self.record['requests'][ask.key]} -> {request.slug} on {ask.target}, "
                      f"kind {request.kind}" if request else "not taken on")
        stranger = self.record.get("stranger")
        if stranger:
            ignored = all(r.issue != stranger for r in self.store.requests())
            self.note(ignored, "an issue with the request label from a non-owner is ignored",
                      f"#{stranger}, filed by {self.agent_bot}, started nothing")
            self.hub("quadlab").close_issue(stranger)

    # -- stage: plan ---------------------------------------------------------------------
    def plan(self) -> None:
        self.drive()
        for ask in sc.REQUESTS:
            request = self.request(ask.key)
            if request is None or request.state != st.R_BRIEF:
                self.note(False, f"{ask.key}: a brief is open for Gate 1",
                          f"state {request.state if request else None}: "
                          f"{request.note if request else ''}")
                continue
            client = self.hub(ask.target).client
            pull = client.pull(request.brief_pr)
            head = pull["head"]["sha"]
            repo = self.workshop(ask.target).repo
            rendered = (repo.read(head, brief_path(request.slug)) or b"").decode()
            runs = {r["name"]: r["conclusion"] for r in client.pages(f"/commits/{head}/check-runs")}
            stages = [r["stage"] for r in self.store.runs(ask.target, request.slug)
                      if r["ok"] and r["component"] == "-"]
            draft = self.daemon.draft(request)
            self.note(bool(rendered) and (pull.get("body") or "").startswith(rendered)
                      and runs.get(CHECK_NAME) == "action_required"
                      and pull["user"]["login"] == self.agent_bot,
                      f"{ask.key}: a brief is open for Gate 1",
                      f"#{request.brief_pr} by {pull['user']['login']}: {len(draft.rows())} "
                      f"row(s), {len(draft.plan['components'])} component(s), "
                      f"{len(draft.plan['questions'])} question(s) with defaults; its text is "
                      f"the plan rendered; {CHECK_NAME} says {runs.get(CHECK_NAME)}; runs: "
                      f"{', '.join(stages)}")

        # The misreading check went through the real back-translation and comparison.
        planted = self.record["planted"].get("misread") or {}
        request = self.request("newton")
        if planted.get("row") and request:
            row, events = planted["row"], self.events(request.slug)
            exposed = [e for e in events if "exposed a mismatch" in e and row in e]
            sent_back = [e for e in events if e.startswith(f"row {row}: the check goes back")]
            draft = self.daemon.draft(request)
            final = draft.checks.get(row, "")
            fault = next(f for f in sc.FAULTS if f.key == "misread")
            self.note(bool(exposed) and bool(sent_back) and final != fault.text.format(row=row)
                      and "1e-2" not in final,
                      "a check that misreads its row is exposed by the back-translation",
                      f"row {row} ({planted['statement'][:90]}): {sent_back[0][:330]} ... The "
                      f"author rewrote it; the brief now says the check asserts: "
                      f"{draft.asserts.get(row, '')[:200]}" if sent_back else
                      f"row {row}: the comparison did not object. Verdict: "
                      f"{draft.verdicts.get(row)}; back-translation: {draft.asserts.get(row)}")
            self.record["misread"] = {"events": sent_back + exposed, "rewritten": final,
                                      "asserts": draft.asserts.get(row),
                                      "gap": draft.gaps.get(row)}
        else:
            self.note(False, "a check that misreads its row is exposed by the back-translation",
                      "the fault was not planted")

        planted = self.record["planted"].get("wrong") or {}
        request = self.request("simpson")
        if planted.get("row") and request and request.state == st.R_BRIEF:
            repo = self.workshop("quadlab").repo
            head = self.hub("quadlab").client.pull(request.brief_pr)["head"]["sha"]
            staged = (repo.read(head, staged_path(request.slug, planted["final"])) or b"").decode()
            draft = self.daemon.draft(request)
            self.note("0.2," in staged, "the wrong check is in the brief the owner approves",
                      f"row {planted['row']}: staged as written by this test; the brief says it "
                      f"asserts: {draft.asserts.get(planted['row'], '')[:240]}")
        self.save()

    # -- stage: gate1 --------------------------------------------------------------------
    def gate1(self) -> None:
        for ask in sc.REQUESTS:
            request = self.request(ask.key)
            if request and request.state == st.R_BRIEF:
                self.approve(ask.key, request.brief_pr, "the brief (Gate 1)")
        self.drive()
        for ask in sc.REQUESTS:
            request = self.request(ask.key)
            by = self.merged_by(ask.key, request.brief_pr) if request and request.brief_pr else ""
            self.note(by == self.gate_bot and request.state not in (st.R_BRIEF, st.R_STOPPED),
                      f"{ask.key}: the approved brief is merged by the gate and the build starts",
                      f"#{request.brief_pr} merged by {by}; now {request.state}: {request.note}")

    # -- stage: decide -------------------------------------------------------------------
    def decide(self) -> None:
        self.drive()
        request = self.request("simpson")
        planted = self.record["planted"].get("wrong") or {}
        decisions = self.store.decisions("quadlab", request.slug) if request else []
        reported = [r for r in self.store.runs("quadlab", request.slug)
                    if r["stage"] == "build" and r["outcome"] == "check_wrong"] if request else []
        self.note(bool(reported), "the builder reports the wrong acceptance check",
                  f"{reported[0]['model']} on component {reported[0]['component']}: "
                  f"{reported[0]['summary'][:300]}" if reported else
                  "no build run ended with check_wrong: "
                  + "; ".join(f"{r['model']} {r['outcome'] or r['failure']}" for r in
                              self.store.runs("quadlab", request.slug) if r["stage"] == "build"))
        if not decisions:
            self.note(False, "the wrong check reaches the owner as a decision", "no decision")
            return
        decision = decisions[0]
        proposal = decision.proposal or {}
        hub = self.hub("quadlab")
        if decision.state == st.D_OPEN:
            pull = hub.client.pull(decision.pr)
            files = [f["filename"] for f in hub.client.pages(f"/pulls/{decision.pr}/files")]
            labels = [label["name"] for label in pull["labels"]]
            comments = [c["body"] for c in hub.client.pages(f"/issues/{request.issue}/comments")]
            told = [c for c in comments if "decision-needed" in c and f"#{decision.pr}" in c]
            self.note(decision.cause == "check_wrong" and "decision-needed" in labels
                      and bool(told) and all(f.startswith(f"specs/{request.slug}/") for f in files)
                      and proposal.get("row") == planted.get("row"),
                      "the wrong check reaches the owner as a decision",
                      f"#{decision.pr} '{pull['title']}', labelled {', '.join(labels)}; it "
                      f"changes only {', '.join(f.rsplit('/', 1)[-1] for f in files)}; "
                      f"recommended: {proposal.get('action')} on row {proposal.get('row')}; "
                      f"the request issue links it")
            self.record["decision"] = {"pr": decision.pr, "proposal": proposal,
                                       "body": pull.get("body")}
            self.approve("simpson", decision.pr, "the decision")
            self.drive()
            decision = self.store.decisions("quadlab", request.slug)[0]
        by = self.merged_by("simpson", decision.pr) if decision.pr else ""
        request = self.request("simpson")
        rebuilt = [r for r in self.store.runs("quadlab", request.slug)
                   if r["stage"] == "build" and r["outcome"] == "done"]
        self.note(decision.state == st.D_MERGED and by == self.gate_bot and bool(rebuilt)
                  and request.state in (st.R_ACCEPTANCE, st.R_SYNC, st.R_DONE),
                  "the owner's approval amends the check and the component is then built",
                  f"decision {decision.state}, #{decision.pr} merged by {by}; "
                  f"{len(rebuilt)} build(s) done since; the request is now {request.state}")

    # -- stage: accept -------------------------------------------------------------------
    def accept(self) -> None:
        for key in ("tidy", "newton", "simpson"):
            ask = ASKS[key]
            self.drive()  # brings a feature up to date if the trunk moved under it
            request = self.request(key)
            if request is None or request.state not in (st.R_ACCEPTANCE, st.R_DONE):
                self.note(False, f"{key}: the evidence report is ready for Gate 2",
                          f"state {request.state if request else None}: "
                          f"{request.note if request else ''}")
                continue
            hub = self.hub(ask.target)
            if request.state == st.R_ACCEPTANCE:
                pull = hub.client.pull(request.acceptance_pr)
                body = pull.get("body") or ""
                rows = [line for line in body.splitlines() if line.startswith("| ")
                        and ("passes" in line or "fails" in line or "not run" in line)]
                self.note("# Evidence report" in body
                          and "Every condition for acceptance holds." in body,
                          f"{key}: the evidence report is ready for Gate 2",
                          f"#{request.acceptance_pr}; " + (" ".join(rows)[:500] if rows else
                                                           "a refactor: no new rows"))
                self.record.setdefault("reports", {})[key] = body
                box = next((line for line in body.splitlines()
                            if line.startswith("- [ ] fine <!-- factory:sample")), None)
                if box:  # the spot check: the owner ticks a box in the report
                    self.owner(ask.target).request(
                        "PATCH", f"/pulls/{request.acceptance_pr}",
                        {"body": body.replace(box, box.replace("[ ]", "[x]"), 1)})
                    self.as_owner("ticked a spot-check box", request.acceptance_pr)
                self.approve(key, request.acceptance_pr, "the evidence report (Gate 2)")
                self.drive()
                request = self.request(key)
            touches = [t["kind"] for t in self.store.touches(ask.target, request.slug)]
            by = self.merged_by(key, request.acceptance_pr)
            issue = hub.issue(request.issue) or {}
            self.note(request.state == st.R_DONE and by == self.gate_bot
                      and len(touches) <= 3 and issue.get("state") == "closed",
                      f"{key}: landed on the trunk with three or fewer owner touches",
                      f"#{request.acceptance_pr} merged by {by}; touches: {', '.join(touches)}; "
                      f"the request issue is {issue.get('state')}"
                      + (f"; a sync with the trunk was needed (#{request.sync_pr})"
                         if request.sync_pr else ""))

    # -- stage: report -------------------------------------------------------------------
    def report(self) -> None:
        summary = {}
        for ask in sc.REQUESTS:
            request = self.request(ask.key)
            if request is None:
                continue
            runs = self.store.runs(ask.target, request.slug)
            by_stage: dict[str, dict] = {}
            for run in runs:
                row = by_stage.setdefault(run["stage"], {"runs": 0, "seconds": 0.0, "cost_usd": 0.0,
                                                         "models": []})
                row["runs"] += 1
                row["seconds"] += run["seconds"] or 0
                row["cost_usd"] += run["cost_usd"] or 0
                if run["model"] not in row["models"]:
                    row["models"].append(run["model"])
            touches = self.store.touches(ask.target, request.slug)
            started = min((r["started_at"] for r in runs), default=None)
            summary[ask.key] = {
                "slug": request.slug, "issue": request.issue, "state": request.state,
                "brief_pr": request.brief_pr, "sync_pr": request.sync_pr,
                "acceptance_pr": request.acceptance_pr,
                "touches": [t["kind"] for t in touches],
                "hours_from_first_run_to_last_touch":
                    round((touches[-1]["at"] - started) / 3600, 2) if touches and started else None,
                "components": [{"name": c.component, "state": c.state, "attempts": c.attempts,
                                "blocks": c.blocks, "pr": c.pr}
                               for c in self.store.components(ask.target, request.slug)],
                "decisions": [{"number": d.number, "cause": d.cause, "state": d.state,
                               "summary": (d.proposal or {}).get("summary")}
                              for d in self.store.decisions(ask.target, request.slug)],
                "runs": by_stage,
            }
            print(f"\n{ask.key} ({request.slug}): {request.state}; touches "
                  f"{', '.join(summary[ask.key]['touches'])}")
            for stage, row in by_stage.items():
                print(f"  {stage:16} {row['runs']:2} run(s) {row['seconds'] / 60:6.1f} min "
                      f"${row['cost_usd']:.2f} at API prices  {', '.join(row['models'])}")
        self.record["summary"] = summary
        self.record["runs"] = [
            {k: r[k] for k in ("target", "slug", "component", "stage", "attempt", "model", "ok",
                               "outcome", "failure", "seconds", "cost_usd", "usage",
                               "quota_before", "quota_after")}
            for r in self.store.runs() if any(r["slug"] == s["slug"] for s in summary.values())]
        self.save()
        done = [key for key, item in summary.items() if item["state"] == st.R_DONE
                and len(item["touches"]) <= 3]
        self.note(len(done) == 3, "two features and one refactor ran end to end",
                  "; ".join(f"{key}: {len(item['touches'])} touch(es)"
                            for key, item in summary.items()))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stamp", default=time.strftime("%m%d-%H%M"))
    parser.add_argument("stages", nargs="*",
                        default=["intake", "plan", "gate1", "decide", "accept", "report"])
    args = parser.parse_args()
    if not os.environ.get("GH_OWNER_TOKEN"):
        sys.exit("GH_OWNER_TOKEN is not set")
    live = Live(args.stamp)
    print(f"stamp {args.stamp}", flush=True)
    for stage in args.stages:
        print(f"\n== {stage}", flush=True)
        getattr(live, stage)()
    failed = [r for r in live.results if not r[0]]
    print(f"\n{len(live.results) - len(failed)}/{len(live.results)} steps as required "
          f"(stamp {args.stamp})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
