"""The weekly report (design section 2.9): one comment a week on a pinned issue, built
from the daemon's own records and the gate's.

It answers six questions: how much of the owner's attention each feature took, how much
merged without the owner, what got past the checks, how often a builder passed the gate
first time, what the work cost of each vendor's usage window, and how healthy the checks
are. A seventh section says how the factory itself ran: starts, runs cut off, errors and
anything the owner had to do by hand.
"""

from __future__ import annotations

import datetime
import json
import time
from pathlib import Path

from factory import gate
from factory import store as st

ISSUE_TITLE = "Factory weekly report"
ISSUE_MARKER = "<!-- factory:weekly-report -->"
ISSUE_BODY = (
    "The factory posts one comment here each week: owner touches per feature, the share of "
    "components that merged without the owner, defects that got past the checks, first-pass "
    "rates by builder model, quota used, check health, and how the factory itself ran.\n\n"
    "Many decisions mean briefs are too vague. A low auto-merge share means checks are thin."
    f"\n\n{ISSUE_MARKER}\n")
TOUCH_TARGET = 3


def gate_records(state_root: Path) -> list[dict]:
    path = state_root / "gate-records.jsonl"
    if not path.exists():
        return []
    found = []
    for line in path.read_text().splitlines():
        try:
            found.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return found


def _stamp(text: str | None) -> float | None:
    """A time the store or the gate wrote, as seconds."""
    if not text:
        return None
    for layout in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.datetime.strptime(text, layout).timestamp()
        except ValueError:
            continue
    return None


def _share(part: float, whole: float) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def _points(fraction: float) -> str:
    """A share of a usage window, in points of the whole window."""
    return f"{100 * fraction:.1f}"


def _delta(run: dict, window: str, field: str, rising: bool) -> float:
    before = ((run.get("quota_before") or {}).get(window) or {}).get(field)
    after = ((run.get("quota_after") or {}).get(window) or {}).get(field)
    if before is None or after is None:
        return 0.0
    moved = (after - before) if rising else (before - after)
    return max(0.0, moved)


def _overlap_hours(spans: list[dict], start: float, end: float) -> float:
    """Hours covered by the spans inside the window, counting overlaps once."""
    clipped = sorted((max(s["since"], start), min(s["until"], end)) for s in spans)
    total, reach = 0.0, start
    for since, until in clipped:
        since = max(since, reach)
        if until > since:
            total += until - since
            reach = until
    return total / 3600


def measure(store: st.Store, records: list[dict], targets: list[str], start: float,
            end: float) -> dict:
    """Everything the report says, as numbers."""
    def mine(row: dict) -> bool:
        return row.get("target") in targets

    def within(moment: float | None) -> bool:
        return moment is not None and start <= moment < end

    requests = [r for r in store.table("requests") if mine(r)]
    finished = [r for r in requests if r["state"] == st.R_DONE
                and within(_stamp(r["updated_at"]))]
    # An exploration ends with a reply and lands nothing, so it is counted apart.
    landed = [r for r in finished if r["kind"] != "explore"]
    explored = [r for r in finished if r["kind"] == "explore"]
    stopped = [r for r in requests if r["state"] == st.R_STOPPED
               and within(_stamp(r["updated_at"]))]
    waiting = [r for r in requests if r["state"] in st.R_ACTIVE]
    touches = [t for t in store.all_touches() if mine(t)]

    features = []
    for request in landed:
        kinds = [t["kind"] for t in touches if t["slug"] == request["slug"]
                 and t["target"] == request["target"]]
        features.append({"target": request["target"], "slug": request["slug"],
                         "issue": request["issue"], "touches": len(kinds),
                         "decisions": sum(k in ("decision", "reply") for k in kinds),
                         "kinds": kinds})

    # Components the gate merged this week, from the gate's own records.
    merges = [r for r in records if mine(r) and r.get("kind") == "component"
              and r.get("merged") and within(_stamp(r.get("at")))]
    merged_keys = {(r["target"], r["slug"], r["component"]) for r in merges}
    by_owner = [r for r in merges if r.get("approved")]
    review_reasons: dict[str, int] = {}
    for record in records:
        if mine(record) and record.get("kind") == "component" and record.get("state") == \
                "review" and within(_stamp(record.get("at"))):
            for reason in record.get("review_reasons") or []:
                review_reasons[reason] = review_reasons.get(reason, 0) + 1

    all_runs = [r for r in store.runs() if mine(r)]
    runs = [r for r in all_runs if start <= r["started_at"] < end]
    by_component: dict[tuple[str, str, str], list[dict]] = {}
    for run in all_runs:
        by_component.setdefault((run["target"], run["slug"], run["component"]), []).append(run)
    builders: dict[str, dict] = {}
    for key in sorted(merged_keys):
        comp_runs = by_component.get(key, ())
        builds = [r for r in comp_runs
                  if r["stage"] == "build"
                  and r["failure"] not in ("usage_limit", "interrupted", "credit")]
        if not builds:
            continue
        blocks = sum(1 for r in comp_runs if r["stage"] == "review" and r["outcome"] == "block")
        label = builds[-1]["model"] + (" (API credit)" if builds[-1]["harness"] == "claude-api"
                                       else "")
        row = builders.setdefault(label, {
            "merged": 0, "first_pass": 0, "attempts": 0, "seconds": 0.0, "cost_usd": 0.0,
            "weekly": 0.0})
        row["merged"] += 1
        row["attempts"] += len(builds)
        row["first_pass"] += len(builds) == 1 and blocks == 0
        for run in builds:
            row["seconds"] += run["seconds"] or 0
            row["cost_usd"] += run["cost_usd"] or 0
            row["weekly"] += _delta(run, "seven_day", "used", rising=True)

    reviews = [r for r in runs if r["stage"] == "review" and r["finished_at"]
               and r["failure"] != "interrupted"]
    same_vendor = [r for r in reviews if r["harness"] == "claude-api"]
    stages: dict[str, dict] = {}
    for run in runs:
        name = run["stage"]
        if name == "build" and run["harness"] == "claude-api":
            name = "build (API credit)"
        row = stages.setdefault(name, {"runs": 0, "seconds": 0.0, "cost_usd": 0.0,
                                               "claude": 0.0, "google": 0.0, "credit": 0.0})
        row["runs"] += 1
        row["seconds"] += run["seconds"] or 0
        if run["harness"] == "claude-api":
            row["credit"] += run["cost_usd"] or 0
        elif run["harness"] == "claude":
            row["cost_usd"] += run["cost_usd"] or 0
            row["claude"] += _delta(run, "seven_day", "used", rising=True)
        else:
            row["google"] += _delta(run, "weekly", "remaining", rising=False)
    parked = {vendor: _overlap_hours([p for p in store.parked_between(start, end)
                                      if p["vendor"] == vendor], start, end)
              for vendor in ("claude", "agy", "claude-api")}

    checks: dict[str, dict] = {}
    seen: dict[tuple, set] = {}
    for record in records:
        if not mine(record) or not within(_stamp(record.get("at"))):
            continue
        for check in record.get("checks") or []:
            row = checks.setdefault(check["id"], {"runs": 0, "failed": 0, "seconds": 0.0,
                                                  "slowest": 0.0, "flaky": 0})
            row["runs"] += 1
            row["failed"] += not check.get("passed")
            row["seconds"] += check.get("seconds") or 0
            row["slowest"] = max(row["slowest"], check.get("seconds") or 0)
            if check.get("tree"):
                seen.setdefault((check["id"], check["tree"]), set()).add(bool(check["passed"]))
    for (check_id, _tree), results in seen.items():
        if len(results) == 2:  # the same check on the same tree both passed and failed
            checks[check_id]["flaky"] += 1

    decisions = [d for d in store.table("decisions") if mine(d)
                 and within(_stamp(d["created_at"]))]
    samples = [s for s in store.samples() if mine(s) and start <= s["at"] < end]
    incidents = store.incidents(start, end)
    nightly = [e for e in store.events_between(start, end)
               if (e["text"] or "").startswith("nightly ") and e["target"] in targets]
    landing = {}
    for name in targets:
        held = gate.standing(records, name)
        landing[name] = {"clean": held.clean, "needed": held.needed, "earned": held.earned}
    return {
        "landing": landing,
        "features": features, "stopped": len(stopped), "waiting": len(waiting),
        "explored": len(explored),
        "merged": len(merges), "auto": len(merges) - len(by_owner),
        "review_reasons": review_reasons, "builders": builders,
        "reviews": len(reviews), "same_vendor": len(same_vendor),
        "stages": stages, "parked": parked, "checks": checks,
        "decisions": {cause: sum(d["cause"] == cause for d in decisions)
                      for cause in sorted({d["cause"] for d in decisions})},
        "samples": {answer: sum(s["answer"] == answer for s in samples)
                    for answer in ("fine", "problem", "not looked")},
        "starts": [json.loads(i["detail"]) for i in incidents if i["kind"] == "start"],
        "errors": [i for i in incidents if i["kind"] == "error"],
        "unreachable": [i for i in incidents if i["kind"] == "unreachable"],
        "interventions": [i for i in incidents if i["kind"] == "intervention"],
        "nightly": {"passed": sum("pass" in e["text"] for e in nightly),
                    "failed": [e["text"] for e in nightly if "FAIL" in e["text"]]},
    }


def weekly(store: st.Store, records: list[dict], targets: list[str], start: float, end: float,
           title: str = "") -> str:
    """The report for one repository's targets, as Markdown."""
    m = measure(store, records, targets, start, end)
    day = "%Y-%m-%d %H:%M"
    out = [f"## {title or 'Weekly report'}", "",
           f"{time.strftime(day, time.localtime(start))} to "
           f"{time.strftime(day, time.localtime(end))}, targets: "
           + ", ".join(f"`{t}`" for t in targets) + ".", ""]

    features = m["features"]
    out += ["### Your attention", ""]
    if features:
        over = [f for f in features if f["touches"] > TOUCH_TARGET]
        out += [f"{len(features)} feature(s) landed. Mean owner touches per feature: "
                f"{sum(f['touches'] for f in features) / len(features):.1f} (target: "
                f"{TOUCH_TARGET} or fewer); {len(over)} went over.", "",
                "| Feature | Request | Touches | Of which decisions | What they were |",
                "| --- | --- | --- | --- | --- |"]
        out += [f"| `{f['slug']}` ({f['target']}) | #{f['issue']} | {f['touches']} | "
                f"{f['decisions']} | {', '.join(f['kinds']) or '-'} |" for f in features]
    else:
        out += ["No feature landed."]
    if m["explored"]:
        out += ["", f"{m['explored']} exploration(s) were answered on their requests. They land "
                "nothing and ask nothing of you."]
    out += ["", f"{m['waiting']} request(s) are in progress and {m['stopped']} stopped this "
            "week."]
    if m["decisions"]:
        out += ["", "Decisions raised: " + ", ".join(f"{n} `{cause}`"
                                                     for cause, n in m["decisions"].items())
                + "."]

    out += ["", "### What merged without you", ""]
    if m["merged"]:
        out += [f"{m['merged']} component(s) merged; {m['auto']} on the checks and the "
                f"reviewer alone ({_share(m['auto'], m['merged'])}), "
                f"{m['merged'] - m['auto']} on your review."]
        if m["review_reasons"]:
            out += ["", "Why changes waited for your review:", ""]
            out += [f"- {reason} ({count})" for reason, count in
                    sorted(m["review_reasons"].items(), key=lambda kv: -kv[1])[:8]]
    else:
        out += ["No component merged."]

    out += ["", "### What got past the checks", ""]
    samples = m["samples"]
    looked = samples["fine"] + samples["problem"]
    out += [f"Spot checks at Gate 2: {looked} looked at, {samples['problem']} marked as a "
            f"problem, {samples['not looked']} not looked at. Escaped defects per feature "
            f"landed: {samples['problem']} over {len(features)}."]

    out += ["", "### Landing", "",
            "| Target | Consecutive clean acceptances | Automatic landing |",
            "| --- | --- | --- |"]
    for name, row in m["landing"].items():
        verdict = "earned" if row["earned"] else f"not yet: {row['needed']} needed"
        out.append(f"| `{name}` | {row['clean']} | {verdict} |")

    out += ["", "### Builders", ""]
    if m["builders"]:
        out += ["| Model | Merged | Passed first time | Attempts per component | Mean run | "
                "Claude's weekly window per component |", "| --- | --- | --- | --- | --- | --- |"]
        for model, row in sorted(m["builders"].items()):
            out.append(
                f"| {model} | {row['merged']} | {_share(row['first_pass'], row['merged'])} | "
                f"{row['attempts'] / row['merged']:.1f} | "
                f"{row['seconds'] / max(1, row['attempts']):.0f} s | "
                f"{_points(row['weekly'] / row['merged'])} points |")
    else:
        out += ["No build merged."]

    out += ["", "### Quota", ""]
    if m["stages"]:
        out += ["| Stage | Runs | Run time | Claude's weekly window | Google's weekly window | "
                "API credit |", "| --- | --- | --- | --- | --- | --- |"]
        for stage, row in sorted(m["stages"].items()):
            out.append(f"| {stage} | {row['runs']} | {row['seconds'] / 60:.1f} min | "
                       f"{_points(row['claude'])} points | {_points(row['google'])} points | "
                       f"${row['credit']:.2f} |")
        out += ["", "Claude reports its window in whole points, so small figures read as 0."]
    else:
        out += ["No agent ran."]
    hours = ", ".join(f"{name} {m['parked'][key]:.1f} h" for key, name in
                      (("claude", "Claude"), ("agy", "Google"), ("claude-api", "API credit")))
    out += ["", f"Hours parked on a usage limit: {hours}. Reviews by a model from the "
            f"builder's vendor: {m['same_vendor']} of {m['reviews']} "
            f"({_share(m['same_vendor'], m['reviews'])})."]

    out += ["", "### Check health", ""]
    if m["checks"]:
        out += ["| Check | Runs | Failed | Mean time | Slowest | Flaky |",
                "| --- | --- | --- | --- | --- | --- |"]
        for check_id, row in sorted(m["checks"].items()):
            out.append(f"| `{check_id}` | {row['runs']} | {row['failed']} | "
                       f"{row['seconds'] / row['runs']:.0f} s | {row['slowest']:.0f} s | "
                       f"{row['flaky'] or '-'} |")
        out += ["", "Flaky: the same check gave both results on the same tree."]
    else:
        out += ["The gate ran no check."]
    nightly = m["nightly"]
    out += ["", f"Nightly stage: {nightly['passed']} result(s) passed, "
            f"{len(nightly['failed'])} failed."
            + ("".join(f"\n- {text}" for text in nightly["failed"][:10]))]

    out += ["", "### How the factory ran", ""]
    starts = m["starts"]
    cut = sum(len(s.get("interrupted") or []) for s in starts)
    out += [f"The daemon started {len(starts)} time(s); {cut} agent run(s) were cut off by a "
            f"stop and run again. Errors in a step: {len(m['errors'])}. Times GitHub or the "
            f"network could not be reached: {len(m['unreachable'])}. Things you did by hand "
            f"to move work on: {len(m['interventions'])}."]
    for incident in m["errors"][:5]:
        out.append(f"- {incident['detail'].splitlines()[0][:200]}")
    return "\n".join(out) + "\n"
