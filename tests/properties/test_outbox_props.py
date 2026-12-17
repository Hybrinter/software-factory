"""What the daemon says on GitHub arrives once, in order, whatever goes wrong on the
way: a reply that is lost after the comment was posted, a line that drops before it,
or the daemon itself stopping at either moment. Also: a step's changes to the
daemon's own records are saved together or not at all."""

from __future__ import annotations

import time

from hypothesis import given, settings
from hypothesis import strategies as st

from factory import store as sto
from factory.config import DEFAULT_ROUTES, Config
from factory.daemon import Daemon
from factory.upkeep import week_bounds, week_of
from fakes import TARGET, FakeHub

FAULT = st.sampled_from(["fine", "lost before", "lost after", "stop before", "stop after"])
MESSAGE = st.tuples(st.sampled_from(["comment", "label", "issue"]), st.integers(1, 3))


class Stop(BaseException):
    """The daemon's process is gone."""


class Faulty(FakeHub):
    """GitHub, with the next calls going wrong as scripted."""

    def __init__(self, faults: list[str]) -> None:
        super().__init__()
        self.faults = list(faults)

    def _call(self, act):
        fault = self.faults.pop(0) if self.faults else "fine"
        if fault == "lost before":
            raise ConnectionError("no route")
        if fault == "stop before":
            raise Stop
        result = act()
        if fault == "lost after":
            raise TimeoutError("no reply")
        if fault == "stop after":
            raise Stop
        return result

    def comment(self, number, body):
        return self._call(lambda: FakeHub.comment(self, number, body))

    def label(self, number, label):
        return self._call(lambda: FakeHub.label(self, number, label))

    def open_issue(self, title, body, labels):
        return self._call(lambda: FakeHub.open_issue(self, title, body, labels))


def daemon_on(store: sto.Store, hub: FakeHub) -> Daemon:
    """Only the parts of a daemon that deliver messages."""
    daemon = Daemon.__new__(Daemon)
    daemon.store, daemon.strict = store, False
    daemon.config = Config({"fix": TARGET}, dict(DEFAULT_ROUTES))
    daemon.sides = lambda target: (None, hub)
    daemon._log = lambda _text: None
    return daemon


@settings(max_examples=300, deadline=None)
@given(st.lists(MESSAGE, min_size=1, max_size=6), st.lists(FAULT, max_size=12))
def test_every_message_arrives_once_and_in_order(messages, faults):
    store, hub = sto.Store(":memory:"), Faulty(faults)
    for index, (action, number) in enumerate(messages):
        if action == "comment":
            store.queue("fix", "comment", number, f"message {index}")
        elif action == "label":
            store.queue("fix", "label", number, f"label-{index}")
        else:
            store.queue("fix", "issue", None, f"message {index}", title=f"issue {index}",
                        labels=["nightly-failed"])
    for _ in range(len(faults) + 2):
        try:
            daemon_on(store, hub).flush()  # each try is a daemon that has just started
        except Stop:
            continue
    assert not store.outgoing()
    posted = [(n, body.split("\n\n<!--")[0]) for n, body in hub.comments]
    wanted = [(n, f"message {i}") for i, (action, n) in enumerate(messages) if action == "comment"]
    assert posted == wanted
    issues = [issue["title"] for issue in hub.issues.values()]
    assert issues == [f"issue {i}" for i, (action, _n) in enumerate(messages) if action == "issue"]
    labels = {(n, f"label-{i}") for i, (action, n) in enumerate(messages) if action == "label"}
    assert set(hub.labels) == labels


WRITE = st.sampled_from(["mark", "event", "incident", "queue", "touch", "park"])


def write(store: sto.Store, what: str, n: int) -> None:
    if what == "mark":
        store.set_mark(f"key-{n % 3}", str(n))
    elif what == "event":
        store.event("fix", "slug", None, f"event {n}")
    elif what == "incident":
        store.incident("error", f"incident {n}")
    elif what == "queue":
        store.queue("fix", "comment", n, "text")
    elif what == "touch":
        store.touch("fix", "slug", "gate1", f"#{n % 2}")
    else:
        store.park("claude", 1e12 + n, "limit")


def everything(store: sto.Store) -> dict:
    return {name: store.db.execute(f"SELECT COUNT(*), MAX(rowid) FROM {name}").fetchone()[:]
            for name in ("marks", "events", "incidents", "outbox", "touches", "parking",
                         "parked_log")}


@given(st.lists(WRITE, max_size=5), st.lists(WRITE, min_size=1, max_size=6), st.integers(0, 6))
def test_a_step_that_stops_part_way_saves_nothing(earlier, step, stop_at):
    store = sto.Store(":memory:")
    for n, what in enumerate(earlier):
        write(store, what, n)
    before = everything(store)
    try:
        with store.atomic():
            for n, what in enumerate(step):
                if n == stop_at:
                    raise Stop
                with store.atomic():  # as when one saved step calls another
                    write(store, what, 100 + n)
    except Stop:
        assert everything(store) == before
    else:
        assert stop_at >= len(step)
    store.set_mark("after", "1")  # and the store still works
    assert store.mark("after") == "1"


@given(st.lists(st.integers(1, 4), max_size=8))
def test_an_owner_action_is_counted_once_however_often_it_is_recorded(numbers):
    store = sto.Store(":memory:")
    for number in numbers:
        store.touch("fix", "slug", "decision", f"#{number}")
    assert len(store.touches("fix", "slug")) == len(set(numbers))


@given(st.floats(min_value=time.mktime((2020, 1, 1, 0, 0, 0, 0, 0, -1)),
                 max_value=time.mktime((2036, 1, 1, 0, 0, 0, 0, 0, -1))))
def test_every_moment_is_inside_the_week_it_is_reported_in(moment):
    start, end = week_bounds(week_of(moment))
    assert start <= moment < end
    assert week_of(start) == week_of(moment) and week_of(end) != week_of(moment)
    assert week_of(start - 1) != week_of(moment)
    assert 6.9 * 86400 < end - start < 7.1 * 86400  # a week, give or take a clock change
