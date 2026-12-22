"""The pool of `git cat-file` readers behind `Repo`."""

from __future__ import annotations

import gc
import threading

from factory import git
from factory.git import Repo


def test_a_repo_collected_while_its_thread_holds_the_pool_does_not_stop_it(fx, monkeypatch):
    """The garbage collector can run anywhere, also between two lines that hold the lock."""
    monkeypatch.setattr(git, "_POOL_LOCK", threading.Lock())  # a failure keeps this one
    gone, kept = Repo(fx.path), Repo(fx.path)
    gone.files(fx.trunk)
    reader = git._BATCH_POOL[gone._repo_id]
    repos = [gone]
    del gone

    def collect() -> None:
        with git._POOL_LOCK:
            repos.clear()
            gc.collect()

    thread = threading.Thread(target=collect, daemon=True)
    thread.start()
    thread.join(timeout=10)
    assert not thread.is_alive(), "the collector waits for a lock its own thread holds"
    kept.files(fx.trunk)  # the next to use the pool closes what was left
    assert reader._closed and reader not in git._BATCH_POOL.values()
    kept.close()
