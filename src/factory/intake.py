"""Requests: how work enters the factory (design section 2.1).

A request is a GitHub issue filed from the form in `.github/ISSUE_TEMPLATE/`, which
gives it the `factory-request` label and a body of `### Heading` sections. An issue is a
request if one of the target's owners wrote it, or took the `draft` label off it: on a
public repository anyone can open an issue, and nobody else may start agents. While it
has the `draft` label it is only a proposal, whoever wrote it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REQUEST_LABEL = "factory-request"
DRAFT_LABEL = "draft"  # a proposal, until an owner takes the label off
STAGED = "staged"  # too large for one brief: a design, and then a request for each stage
KINDS = ("feature", "refactor", "analysis", "explore", STAGED)
NO_RESPONSE = "_No response_"
_HEADING = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
_TICKED = re.compile(r"-\s*\[x\]", re.IGNORECASE)
_SLUG_JUNK = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class Request:
    number: int
    author: str
    title: str
    kind: str
    what: str
    why: str = ""
    constraints: str = ""
    council: bool = False  # two planners write the plan together
    target: str | None = None  # named only where one repository holds several targets

    def text(self) -> str:
        """The request as the planner and builders see it."""
        parts = [f"Title: {self.title}", f"What:\n{self.what}"]
        if self.why:
            parts.append(f"Why:\n{self.why}")
        if self.constraints:
            parts.append(f"Constraints:\n{self.constraints}")
        return "\n\n".join(parts)


def parse_form(body: str) -> dict[str, str]:
    """The sections of an issue-form body, keyed by lower-case heading."""
    sections: dict[str, str] = {}
    matches = list(_HEADING.finditer(body or ""))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        value = body[match.end():end].strip()
        sections[match.group(1).strip().lower()] = "" if value == NO_RESPONSE else value
    return sections


def is_draft(issue: dict) -> bool:
    """Whether an issue as the GitHub API returns it still has the draft label."""
    names = (label["name"] if isinstance(label, dict) else label
             for label in issue.get("labels") or [])
    return DRAFT_LABEL in (name.lower() for name in names)


def parse_request(issue: dict) -> Request:
    """A request from an issue as the GitHub API returns it."""
    body = (issue.get("body") or "").replace("\r\n", "\n")
    form = parse_form(body)
    kind = form.get("kind", "feature").strip().lower().split()[0] if form.get("kind") \
        else "feature"
    return Request(
        number=issue["number"],
        author=(issue.get("user") or {}).get("login", ""),
        title=(issue.get("title") or "").strip(),
        kind=kind,
        what=form.get("what") or body.strip(),
        why=form.get("why", ""),
        constraints=form.get("constraints", ""),
        council=bool(_TICKED.search(form.get("council", ""))),
        target=(form.get("target") or "").strip().lower() or None,
    )


def slug_for(title: str, number: int) -> str:
    """A feature's slug: a few words of the title and the issue number, which makes it
    unique."""
    words = [w for w in _SLUG_JUNK.sub(" ", title.lower()).split() if w]
    stem = ""
    for word in words:
        if len(stem) + len(word) + 1 > 28:
            break
        stem = f"{stem}-{word}" if stem else word
    return f"{stem or 'request'}-{number}"
