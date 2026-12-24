"""The announcement on the owner's two pull requests: the brief and the acceptance.

Both say precisely what the gate enforces, which is not the same as what the work is for.
So an agent also writes each one up the way a software company announces a feature to its
users: one HTML page, on the pull request's Artifacts tab. Before Gate 1 it is written from
the brief, and before Gate 2 from what was built.

Nothing waits for it. It is a piece of work of its own, beside the request's, and if it
cannot be written or published the pull request goes on without it. A page is kept on disk
until its subject changes, so a new commit that says the same is given the page there is.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from factory import store as st
from factory.agents import BUILDER_TOOLS
from factory.brief import brief_path
from factory.gate import read_contract
from factory.prompts import ANNOUNCE_OUTCOMES, ANNOUNCE_SCHEMA, announce_prompt

ANNOUNCEMENT = "+announcement"  # where its runs are recorded; no component can have this name
ARTIFACT = "Announcement"  # what the owner sees on the Artifacts tab
PAGE = "announcement.html"  # what the agent writes
BRIEF, ACCEPTANCE = "brief", "acceptance"
MAX_TRIES = 4  # for one commit
MAX_PAGE_BYTES = 500_000
# GitHub shows the page in a frame that runs no script tags, loads nothing and follows no link.
REFUSED_TAGS = {"script", "link", "iframe", "object", "embed", "base", "form"}
LOADING = {"src", "srcset", "poster", "data", "href", "xlink:href", "action"}
CSS_LOAD = re.compile(r"@import|url\(\s*['\"]?(?!data:|#)", re.IGNORECASE)


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: set[str] = set()
        self.problems: list[str] = []
        self._style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        self._style = tag == "style"
        if tag in REFUSED_TAGS:
            self.problems.append(f"It has a `<{tag}>` tag.")
        for name, value in attrs:
            value = (value or "").strip()
            if name in LOADING and not value.startswith(("data:", "#")):
                self.problems.append(f"`{name}=\"{value[:80]}\"` points outside the page.")
            elif name == "style" and CSS_LOAD.search(value):
                self.problems.append("A `style` attribute loads something from outside the page.")

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._style = False

    def handle_data(self, data: str) -> None:
        if self._style and CSS_LOAD.search(data):
            self.problems.append("The styles load something from outside the page.")


def page_problems(html: str) -> list[str]:
    """Why a page would not show properly where it is published."""
    if len(html.encode("utf-8", "replace")) > MAX_PAGE_BYTES:
        return [f"It is larger than {MAX_PAGE_BYTES // 1000} kB."]
    reader = _Reader()
    reader.feed(html)
    reader.close()
    if not html.lstrip().lower().startswith("<!doctype html"):
        reader.problems.insert(0, "It does not start with `<!doctype html>`.")
    reader.problems += [f"It has no `<{tag}>`." for tag in ("title", "h1")
                        if tag not in reader.tags]
    return list(dict.fromkeys(reader.problems))


class AnnounceSteps:
    """Mixed into the daemon."""

    @staticmethod
    def announce_key(request: st.RequestState, which: str) -> str:
        return f"announce:{request.target}/{request.slug}/{which}"

    def announcement_due(self, request: st.RequestState) -> tuple[str, int, str, dict] | None:
        """The pull request that should have a page and has not: which of the two it is, its
        number, its commit and how earlier tries at that commit went."""
        if request.kind == "staged":
            return None  # each stage has its own
        if request.state == st.R_BRIEF:
            which, number, head = BRIEF, request.brief_pr, request.head
        elif request.state == st.R_ACCEPTANCE \
                and self.change_of(request.target, request.slug) is None:
            target = self.config.target(request.target)
            workshop = self.sides(target)[0]
            which, number = ACCEPTANCE, request.acceptance_pr
            head, trunk = workshop.tip(target.feature_branch(request.slug)), \
                workshop.tip(target.trunk)
            if not head or not trunk or not workshop.repo.is_ancestor(trunk, head):
                return None  # it is about to be synced
        else:
            return None
        if not number or not head:
            return None
        record = json.loads(self.store.mark(self.announce_key(request, which)) or "{}")
        if (record.get("pr"), record.get("head")) != (number, head):
            record = {"pr": number, "head": head, "tries": 0, "again": 0, "problem": ""}
        if record.get("done") or record["tries"] >= MAX_TRIES or record["again"] > self.clock():
            return None
        return which, number, head, record

    def announce_step(self, request: st.RequestState) -> bool:
        """Write the page if there is none for what the pull request holds, and publish it."""
        due = self.announcement_due(request)
        if due is None:
            return False
        which, number, head, record = due
        kept = self.announcement_at(request, which, head)
        if not kept.exists():
            problem = self.write_announcement(request, which, head, record, kept)
            if problem is None:
                return False  # the vendor's queue is parked
            if problem:
                return self.announce_failed(request, which, record, problem)
        hub = self.sides(self.config.target(request.target))[1]
        problem = hub.publish_page(number, ARTIFACT, kept.read_text(encoding="utf-8"), head)
        if problem:
            return self.announce_failed(request, which, record,
                                        f"GitHub did not take it: {problem}", rewrite=False)
        self.store.set_mark(self.announce_key(request, which), json.dumps(
            {**record, "done": True}))
        self.note(request, f"the announcement is on #{number}")
        return True

    def announcement_at(self, request: st.RequestState, which: str, head: str) -> Path:
        """Where the page is kept. The name changes with what the page is about: the brief,
        and at the end also every file the work changed."""
        target = self.config.target(request.target)
        workshop = self.sides(target)[0]
        about = hashlib.sha256(workshop.repo.read(head, brief_path(request.slug)) or b"")
        if which == ACCEPTANCE:
            for entry in workshop.repo.diff(workshop.tip(target.trunk), head):
                about.update(f"\0{entry.path}\0{entry.new_sha}".encode("utf-8", "surrogateescape"))
        return self.state_root / "announcements" / request.target / request.slug \
            / f"{which}-{about.hexdigest()[:16]}.html"

    def announce_failed(self, request: st.RequestState, which: str, record: dict, why: str,
                        rewrite: bool = True) -> bool:
        """Try again later, a few times. The owner is not told: they can do without it."""
        tries = record["tries"] + 1
        self.store.set_mark(self.announce_key(request, which), json.dumps({
            **record, "tries": tries, "again": self.clock() + 60 * 2 ** tries,
            "problem": why[:1000] if rewrite else record["problem"]}))
        self.note(request, f"no announcement on #{record['pr']}"
                  + (", and none will be tried" if tries >= MAX_TRIES else " yet")
                  + f": {why[:300]}")
        return True

    def write_announcement(self, request: st.RequestState, which: str, head: str, record: dict,
                           kept: Path) -> str | None:
        """Have the page written. Empty when it is in `kept`, None when the vendor's queue is
        parked, and otherwise what went wrong."""
        target = self.config.target(request.target)
        repo, trunk = self.sides(target)[0].repo, self.sides(target)[0].tip(target.trunk)
        contract = read_contract(repo, trunk)
        changed = [] if which == BRIEF else [
            (entry.status, entry.path) for entry in repo.diff(trunk, head)
            if not entry.path.startswith("specs/")]
        env = {}
        if contract.environment.seed_env:
            env[contract.environment.seed_env] = "0"
        scratch = Path(tempfile.mkdtemp(prefix="factory-announce-"))
        try:
            worktree = scratch / "work"
            repo.export(repo.tree(head), worktree)
            page = worktree / PAGE
            page.unlink(missing_ok=True)
            result = self.run_agent(
                request.target, request.slug, ANNOUNCEMENT, "announce",
                prompt=announce_prompt(
                    contract, request=self.draft(request).request or "", page=PAGE,
                    brief=(repo.read(head, brief_path(request.slug)) or b"").decode(
                        "utf-8", "replace"),
                    built=which == ACCEPTANCE, changed=changed, problem=record["problem"]),
                schema=ANNOUNCE_SCHEMA, outcomes=ANNOUNCE_OUTCOMES, tools=BUILDER_TOOLS,
                worktree=worktree, attempt=record["tries"] + 1, env=env,
                image=self._images(repo, contract, trunk),
                cpus=contract.environment.cpus, memory_gb=contract.environment.memory_gb + 2,
                data=self.data_mounts(target, contract))
            if result is None:
                return None
            if not result.ok:
                return f"the writer gave no result ({result.failure}): {result.summary}"
            if result.outcome != "written":
                return f"the writer could not write it: {result.summary}"
            if page.is_symlink() or not page.is_file() \
                    or page.stat().st_size > MAX_PAGE_BYTES:
                return f"There was no usable file at `{PAGE}`."
            html = page.read_bytes().decode("utf-8", "replace")
        finally:
            self.discard(scratch)
        if self.scanner.scan(html, "the announcement"):
            return "It held a credential, so it was discarded."
        if problems := page_problems(html):
            return " ".join(problems)[:1000]
        kept.parent.mkdir(parents=True, exist_ok=True)
        beside = kept.with_name(kept.name + ".new")
        beside.write_text(html, encoding="utf-8")
        os.replace(beside, kept)
        for old in kept.parent.glob(f"{which}-*.html"):
            if old != kept:
                old.unlink()
        return ""
