"""The announcement: a page on the brief and on the acceptance pull request that says what
the work is, which nothing waits for."""

from __future__ import annotations

import json

import pytest

from factory import store as st
from factory.announcing import ANNOUNCEMENT, MAX_TRIES, page_problems
from factory.config import RepoConfig
from factory.sides import Hub
from factory.status import Status
from fakes import ANNOUNCED, TOKEN, World, write
from test_changes import SHOUT
from test_pipeline import C1, C1_PATH, FORM, GOOD, PLAN, SLUG, request, to_acceptance, to_brief
from test_status import on_disk


@pytest.fixture
def world(fx, tmp_path) -> World:
    world = World(fx, tmp_path, feature=False)
    world.hub.file(7, "Add cube", FORM.format(kind="feature"))
    world.agents.tasks = {"plan": [PLAN], "acceptance": [write({C1_PATH: C1})]}
    world.agents.builds = [GOOD]
    return world


def writes(html: str):
    def script(kw) -> dict:
        (kw["worktree"] / "announcement.html").write_text(html)
        return {"outcome": "written", "summary": "Wrote it."}
    return script


def test_both_of_the_owners_pull_requests_get_a_page(world):
    seen = {}

    def look(kw) -> dict:
        seen[len(seen)] = (kw["worktree"] / "src/calc/cube.sh").exists()
        return writes(ANNOUNCED)(kw)

    world.agents.tasks["announce"] = [look, look]
    brief = to_brief(world)
    assert world.hub.pages[brief] == ("Announcement", ANNOUNCED, request(world).head)
    acceptance = to_acceptance(world)
    tip = world.fx.repo.commit(f"refs/heads/feat/{SLUG}")
    assert world.hub.pages[acceptance] == ("Announcement", ANNOUNCED, tip)
    assert set(world.hub.pages) == {brief, acceptance}  # not on the component's
    first, second = world.agents.calls("announce")
    assert first["model"] == "gemini-4-neon-high"
    assert "Add a cube function." in first["prompt"] and "cube 3 is 27" in first["prompt"]
    assert "not yet built" in first["prompt"] and "Files the work changed" not in first["prompt"]
    assert "- A `src/calc/cube.sh`" in second["prompt"] and "specs/" not in \
        second["prompt"].split("## Files the work changed")[1]
    assert seen == {0: False, 1: True}  # the code is there to be read once it is built
    world.run()
    assert len(world.agents.calls("announce")) == 2


def test_a_revised_brief_gets_a_new_page(world):
    brief = to_brief(world)
    world.hub.say(brief, "Say more.")
    world.agents.tasks["plan"] = [{**PLAN, "summary": "Adds a cube function, for volumes."}]
    world.run()
    assert "for volumes" in world.agents.calls("announce")[1]["prompt"]
    assert world.hub.pages[brief][2] == request(world).head


def test_a_sync_with_the_trunk_keeps_the_page_and_moves_it_to_the_new_commit(world):
    acceptance = to_acceptance(world)
    old = world.hub.pages[acceptance]
    world.commit("trunk", {"docs/notes.md": "the trunk moved\n"})
    world.run()
    tip = world.fx.repo.commit(f"refs/heads/feat/{SLUG}")
    assert request(world).state == st.R_ACCEPTANCE and tip != old[2]
    assert world.hub.pages[acceptance] == (*old[:2], tip)
    assert len(world.agents.calls("announce")) == 2  # the brief's and this one


def test_the_brief_can_be_approved_without_a_page(world):
    """The writer fails every time, and then its vendor has no quota left."""
    world.agents.tasks["announce"] = [{"outcome": "cannot", "summary": "Nothing here."}]
    brief = to_brief(world)
    assert not world.hub.pages
    world.store.park("agy", world.daemon.clock() + 3600, "used up")
    world.approve(brief)
    world.run()
    assert request(world).state == st.R_BUILDING
    assert "Nothing here." not in world.hub.said(7)  # the owner is not bothered with it


def test_a_page_that_cannot_be_shown_is_written_again_a_few_times(world):
    now = [1000.0]
    world.daemon.clock = lambda: now[0]
    world.agents.tasks["announce"] = [
        writes(ANNOUNCED + "<script>x()</script>"), writes(ANNOUNCED + TOKEN)] \
        + [writes("<h1>Cube</h1>")] * MAX_TRIES
    to_brief(world)
    assert len(world.agents.calls("announce")) == 1  # not again at once
    for _ in range(MAX_TRIES + 2):
        now[0] += 3600
        world.run()
    calls = world.agents.calls("announce")
    assert len(calls) == MAX_TRIES and not world.hub.pages
    assert "It has a `<script>` tag." in calls[1]["prompt"]
    assert "held a credential" in calls[2]["prompt"] and TOKEN not in calls[2]["prompt"]


def test_a_page_github_did_not_take_is_kept_and_sent_again(world):
    now, answers = [1000.0], ["503 try later", None]
    world.daemon.clock = lambda: now[0]
    taken = world.hub.publish_page
    world.hub.publish_page = lambda *page: answers.pop(0) or taken(*page)
    brief = to_brief(world)
    assert not world.hub.pages
    now[0] += 3600
    world.run()
    assert world.hub.pages[brief][1] == ANNOUNCED
    assert len(world.agents.calls("announce")) == 1


def test_there_is_no_page_while_the_brief_is_being_changed(world):
    to_acceptance(world)
    world.agents.tasks["plan"] = [SHOUT]
    world.hub.say(7, "Loud.")
    request(world)
    world.store.set_mark(world.daemon.announce_key(request(world), "acceptance"), None)
    world.daemon.take_words(request(world), None, world.daemon.heard(
        request(world), world.hub, None, None, None))
    assert world.daemon.announcement_due(request(world)) is None


@pytest.mark.parametrize("html, told", [
    (ANNOUNCED, None),
    (ANNOUNCED + "<style>a{background:url(data:image/png;base64,AA)}</style>"
     "<svg><use href='#a'/></svg><a href='#top'>Up</a><img src='data:image/png;base64,AA'>", None),
    (ANNOUNCED + "<p>Run <code>curl https://example.com</code></p>", None),
    ("<title>x</title><h1>x</h1>", "doctype"),
    ("<!doctype html><title>x</title>", "no `<h1>`"),
    (ANNOUNCED + "<link rel=stylesheet href='#x'>", "`<link>` tag"),
    (ANNOUNCED + "<img src='https://example.com/a.png'>", "outside the page"),
    (ANNOUNCED + "<a href='https://example.com'>More</a>", "outside the page"),
    (ANNOUNCED + "<style>@import 'x.css';</style>", "styles load"),
    (ANNOUNCED + "<p style='background:url(//example.com/a)'>x</p>", "`style` attribute"),
    (ANNOUNCED + "x" * 600_000, "larger than"),
])
def test_what_a_page_may_hold(html, told):
    problems = page_problems(html)
    assert problems == [] if told is None else any(told in p for p in problems), problems


def test_the_page_is_put_on_the_commit_it_is_about():
    class Client:
        answer = (201, {"number": 1})

        def request(self, *asked):
            self.asked = asked
            return self.answer

    client = Client()
    hub = Hub(RepoConfig("t", "o/r", "main", "f/", "w/", ("o",)), client)
    assert hub.publish_page(5, "An announcement", "<h1>x</h1>", "a" * 40) is None
    assert client.asked == ("PUT", "/pulls/5/artifacts/An%20announcement", {
        "type": "embedded_html", "body": "<h1>x</h1>", "commit_oid": "a" * 40})
    client.answer = (404, {"message": "Not Found"})
    assert hub.publish_page(5, "x", "y", "z") == "404 Not Found"


def test_the_status_page_shows_the_writer_beside_the_request_and_not_as_planning(world):
    status: Status = on_disk(world)
    slots = []

    def look(kw) -> dict:
        slots.extend(status.snapshot(fresh=True)["slots"])
        return writes(ANNOUNCED)(kw)

    world.agents.tasks["announce"] = [look]
    world.run()
    [slot] = [s for s in slots if s["component"] == ANNOUNCEMENT]
    [found] = status.snapshot(fresh=True)["requests"]
    [run] = found["announcements"]
    assert slot["runs"] == [run["id"]] and run["stage"] == "announce"
    assert "announce" not in [r["stage"] for r in found["planning"]]
    json.dumps(found)
