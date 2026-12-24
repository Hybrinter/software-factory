"""Hearing the owner on the request itself (design section 2.2).

The planner always plans on defaults. A question whose answer would change the plan is
asked on the request's issue before any check is written. What the owner writes there is
acted on whatever the request is doing: it answers a question, revises a plan or a brief,
or starts a stopped request again. After Gate 1 the brief is a contract, and what is written
goes through `changes.py`.

What has been heard is one mark in the database, saved in the same `atomic()` block as
the change it caused. A daemon stopped before that reads the same words again.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from string import ascii_lowercase

from factory import intake
from factory import store as st

DECISION_LABEL = "decision-needed"
EDITED = "The owner edited the request. It is shown above as it now stands."
MAX_OPTIONS = 9
RETRY = "retry"
_PICK = re.compile(r"(\d+)\s*[.):]?\s*\(?([a-z])\)?(?![a-z])")


@dataclass
class Heard:
    """What the owner has written since the factory last acted on it, oldest first."""

    issue: dict | None
    asked: intake.Request | None
    words: list[tuple[str, str]] = field(default_factory=list)
    mark: str | None = None  # to save if any of it was on the issue
    pull: int | None = None  # the pull request that was read too
    seen: str | None = None  # the newest word on it


def _plain(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(".")


def is_retry(text: str) -> bool:
    return _plain(text).strip("`!") == RETRY


def match_option(text: str, options: list[str]) -> int | None:
    return next((n for n, option in enumerate(options) if _plain(option) == _plain(text)), None)


def options_of(question: dict) -> tuple[list[str], int]:
    """A question's options, and which of them is the default."""
    options = list(question["options"])
    default = match_option(question["default"], options)
    return (options, default) if default is not None else ([question["default"], *options], 0)


def question_list(questions: list[dict]) -> str:
    lines = []
    for number, question in enumerate(questions, 1):
        lines.append(f"{number}. {' '.join(question['question'].split())}")
        options, default = options_of(question)
        lines += [f"   - ({letter}) {' '.join(option.split())}"
                  + (" **(default)**" if index == default else "")
                  for index, (letter, option) in enumerate(
                      zip(ascii_lowercase, options, strict=False))]
        # Where two planners still differ, what each chose and why.
        lines += [f"   - {who} chose {ascii_lowercase[option]}: {why}"
                  for who, option, why in question.get("views", [])]
    return "\n".join(lines)


def read_answers(texts: list[str], questions: list[dict]) -> list[int] | None:
    """The option chosen for each question, if every text is only picks such as `1b 2a` or
    the word `defaults`. A question nobody mentions keeps its default. None when the owner
    wrote anything else, which is for the planner to read."""
    choices = [options_of(question) for question in questions]
    picked = [default for _options, default in choices]
    if not texts or not questions:
        return None
    for text in texts:
        own = [line for line in text.splitlines() if not line.lstrip().startswith(">")]
        text = " ".join(own).lower().strip(" .!`")
        if text in ("default", "defaults"):
            continue
        if len(questions) == 1 and re.fullmatch(r"\(?[a-z]\)?", text):
            text = f"1{text}"
        picks = _PICK.findall(text)
        if not picks or re.sub(r"[\s,;.`-]", "", _PICK.sub("", text)):
            return None
        for number, letter in picks:
            question, option = int(number) - 1, ascii_lowercase.index(letter)
            if not 0 <= question < len(choices) or option >= len(choices[question][0]):
                return None
            picked[question] = option
    return picked


class AskingSteps:
    """Mixed into the daemon."""

    # -- what the owner has written ------------------------------------------------------
    def heard_key(self, request: st.RequestState) -> str:
        return f"heard:{request.target}/{request.slug}"

    def heard_mark(self, since: str, asked: intake.Request) -> str:
        return json.dumps([since, hashlib.sha256(asked.text().encode()).hexdigest()[:16]])

    def new_words(self, request: st.RequestState, hub,
                  asked: intake.Request) -> tuple[list[tuple[str, str]], str]:
        """What the owner wrote on the request since the factory last acted on it, oldest
        first as (time, text), and the mark to save with whatever acts on it. An edit of
        the request counts, and sorts after every comment."""
        saved = self.store.mark(self.heard_key(request))
        if saved is None:
            # Taken on before the factory listened here. What was said until now is past.
            mark = self.heard_mark(self.now(), asked)
            self.store.set_mark(self.heard_key(request), mark)
            return [], mark
        since, known = json.loads(saved)
        words = hub.owner_words(request.issue, since, self.config.target(request.target).owners)
        mark = self.heard_mark(max([since, *(at for at, _body in words)]), asked)
        _since, digest = json.loads(mark)
        if digest != known:
            words = [*words, (f"edit {digest}", EDITED)]
        return words, mark

    def act_on_words(self, request: st.RequestState, words: list[tuple[str, str]], mark: str,
                     touch: str, reply: str) -> None:
        """Save the request with the words that moved it, and say so on the issue."""
        with self.store.atomic():
            self.store.save_request(request)
            self.store.set_mark(self.heard_key(request), mark)
            self.store.touch(request.target, request.slug, touch,
                             f"#{request.issue}@{words[-1][0]}")
            self.tell_owner(request, reply, decision=False)
        self.note(request, request.note)

    def closed(self, request: st.RequestState, issue: dict) -> bool:
        """Whether the owner closed the request, which stops it and withdraws the brief or the
        finished work that was offered to them."""
        if issue.get("state") != "closed":
            return False
        change = self.change_of(request.target, request.slug)
        offered = [request.acceptance_pr, change.pr if change else None] \
            if self.store.resume_state(request) == st.R_BUILDING else \
            [] if request.state == st.R_BUILDING else [request.brief_pr]
        request.state, request.note = st.R_STOPPED, "the request was closed"
        with self.store.atomic():
            self.store.save_request(request)
            if request.kind == intake.STAGED:
                offered += self.drop_stages(request)
            for number in filter(None, offered):
                self.store.queue(request.target, "close", number)
        self.note(request, request.note)
        return True

    @staticmethod
    def revising(draft) -> str:
        return "Both planners will read it." if draft.council_sits else "Revising the plan."

    # -- questions -----------------------------------------------------------------------
    def ask(self, request: st.RequestState, draft, questions: list[dict]) -> bool:
        draft.asking = questions
        draft.save()
        example = "`1b 2a`" if len(questions) > 1 else "`1b`"
        with self.store.atomic():
            request.state, request.note = st.R_QUESTIONS, "the planner asked the owner"
            self.store.save_request(request)
            self.tell_owner(request, f"Reply like {example}, in words, or `defaults`.\n\n"
                            + question_list(questions))
        self.note(request, f"the planner asked {len(questions)} question(s)")
        return True

    def answer_step(self, request: st.RequestState) -> bool:
        """The planner asked; nothing moves until the owner writes on the issue. If the
        answers are the defaults the plan already stands on them, and no agent runs."""
        _workshop, hub = self.sides(self.config.target(request.target))
        issue = hub.issue(request.issue)
        if issue is None:
            return False
        if self.closed(request, issue):
            return True
        filed = intake.parse_request(issue)
        words, mark = self.new_words(request, hub, filed)
        if not words:
            return False
        draft = self.draft(request)
        questions = draft.asking
        texts = [body for _at, body in words]
        said = [body for body in texts if body != EDITED]
        revising = self.revising(draft)
        picked = read_answers(texts, questions)
        if picked is None:
            if questions and said:
                draft.answer(" / ".join(q["question"] for q in questions), "\n\n".join(said))
            draft.revise([(words[-1][0], "You asked:\n\n" + question_list(questions)
                           + "\n\nThe owner wrote:\n\n" + "\n\n".join(texts))],
                         answering=True, request=filed.text())
            reply = revising
        else:
            stands, lines = True, []
            for question, option in zip(questions, picked, strict=True):
                options, default = options_of(question)
                stands = stands and option == default
                draft.answer(question["question"], options[option])
                lines.append(f"- {question['question']} The owner chose: {options[option]}")
            entry = (words[-1][0], "\n".join(lines))
            reply = "Taken: " + ", ".join(f"{number}{ascii_lowercase[option]}" for number, option
                                          in enumerate(picked, 1)) + "."
            if stands:
                draft.settle(entry)
            else:
                draft.revise([entry], answering=True)
                reply += f" {revising}"
        draft.asked += [q["question"] for q in questions if q["question"] not in draft.asked]
        draft.save()
        request.state, request.failures = st.R_DRAFTING, 0
        request.note = "the owner answered the planner's questions"
        with self.store.atomic():
            self.store.queue(request.target, "unlabel", request.issue, DECISION_LABEL)
            self.act_on_words(request, words, mark, "answer", reply)
        return True

    # -- a stopped request ---------------------------------------------------------------
    def resume(self, request: st.RequestState, hub, issue: dict) -> bool:
        """Start a stopped request again if its owner has written on it since. Until Gate 1
        any comment does, and is planned with. After it only `retry` does, and whatever else
        was written is then taken as a change."""
        if request.kind == "explore":
            return False
        looked = self.__dict__.setdefault("_looked", {})
        key, stamp = (request.target, request.issue), issue.get("updated_at")
        if stamp and looked.get(key) == stamp:
            return False  # nothing on the issue has changed since the last look
        filed = intake.parse_request(issue)
        words, mark = self.new_words(request, hub, filed)
        state = self.store.resume_state(request)
        news = [(at, body) for at, body in words if not is_retry(body)]
        if not words or (state == st.R_BUILDING and news == words):
            looked[key] = stamp
            return False
        if news and state == st.R_DRAFTING:
            draft = self.draft(request)
            draft.revise(news, request=filed.text())
            draft.save()
        request.state = state
        request.failures, request.note = 0, "the owner started it again"
        if state == st.R_BUILDING:
            return self.take_words(request, self.change_of(request.target, request.slug),
                                   Heard(issue, filed, words, mark), started=True)
        with self.store.atomic():
            self.store.queue(request.target, "unlabel", request.issue, DECISION_LABEL)
            self.act_on_words(request, words, mark, "reply", "Started again.")
        return True
