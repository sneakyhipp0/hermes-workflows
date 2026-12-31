"""A workflow card in Standby pauses, and Ready goes on with the same run. Needs a Hermes with the Standby column."""
import importlib
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kanban_cards import CHANGES, World, kb  # noqa: E402

pytest.importorskip("hermes_cli.kanban_standby", reason="this Hermes has no Standby column")


def move(w, tid, status):
    """A drag on the Kanban page, through its real backend."""
    api = importlib.import_module("plugins.kanban.dashboard.plugin_api")
    w.db(lambda c: api._patch_status(c, tid, api.UpdateTaskBody(status=status), False))


def spin(w, n=6):
    for _ in range(n):
        w.runner.step_once()
        w.tick()
        time.sleep(0.02)


def wait(what, timeout=8):
    end = time.time() + timeout
    while not what():
        assert time.time() < end
        time.sleep(0.01)


def titles(run):
    return [e["title"] for e in run["executions"] if e["status"] == "done"]


@pytest.fixture
def busy(tmp_path, monkeypatch):
    """A card whose first step is at work until `go` is set."""
    go = threading.Event()
    w = World(tmp_path, monkeypatch, [("Implement", lambda m: go.wait(8) and "Built.\nSTATUS: DONE"),
                                      ("Review", "Good.\nVERDICT: PASS")])
    tid = w.card()
    w.tick()
    w.runner.step_once()
    wait(lambda: w.api.calls)
    yield w, tid, go
    go.set()


def test_the_step_at_work_finishes_and_ready_goes_on_from_there(busy):
    w, tid, go = busy
    first = w.run_of(tid)["id"]
    move(w, tid, "standby")
    spin(w)
    assert w.run_of(tid)["status"] == "paused" and w.run_of(tid)["card"]["phase"] == "standby"
    assert "\"Implement\" was already at work" in w.comments(tid)[-1]
    go.set()
    wait(lambda: titles(w.run_of(tid)) == ["Implement"])
    spin(w)
    assert len(w.api.calls) == 1 and w.task(tid).status == "standby"          # its result is kept; no review starts
    assert sum(c.startswith("Paused.") for c in w.comments(tid)) == 1
    move(w, tid, "ready")
    w.until(tid, "done")
    run = w.run_of(tid)
    assert run["id"] == first and len(w.api.calls) == 2 and titles(run) == ["Implement", "Review"]


@pytest.mark.parametrize("back", ["ready", "todo"])
def test_in_and_out_between_two_looks_never_restarts_the_run(busy, back):
    w, tid, go = busy
    first = w.run_of(tid)["id"]
    move(w, tid, "standby")
    move(w, tid, back)
    if back == "todo":
        w.db(kb.recompute_ready)                                              # Kanban itself moves a free card on
    w.tick()
    go.set()
    w.until(tid, "done")
    assert w.run_of(tid)["id"] == first and len(w.api.calls) == 2


def test_another_card_can_run_meanwhile_and_the_paused_one_waits_its_turn(busy, tmp_path):
    w, tid, go = busy
    other = tmp_path / "other"
    other.mkdir()
    second = w.card(folder=other, title="Second")
    move(w, tid, "standby")
    spin(w)
    assert w.task(second).status == "ready"                                   # the step still at work keeps the slot
    go.set()
    w.until(second, "done")
    assert w.task(tid).status == "standby" and w.run_of(tid)["status"] == "paused"


def test_a_comment_while_parked_is_used_afterwards(busy):
    w, tid, go = busy
    move(w, tid, "standby")
    w.tick()
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Use blue"))
    go.set()
    wait(lambda: titles(w.run_of(tid)) == ["Implement"])
    move(w, tid, "ready")
    w.tick()
    w.tick()
    assert w.run_of(tid)["amendments"] == ["Use blue"]
    w.until(tid, "done")


def test_resume_on_the_page_does_not_start_a_parked_card(busy):
    w, tid, go = busy
    rid = w.run_of(tid)["id"]
    move(w, tid, "standby")
    w.tick()
    with pytest.raises(w.mod.HTTPException) as e:
        w.mod.resume_run(rid)
    assert e.value.status_code == 409 and "Standby" in e.value.detail
    w.store.update_run(rid, lambda r: r.update(status="running"))             # by any other way
    w.tick()
    assert w.run_of(tid)["status"] == "paused"


def test_a_card_that_waits_for_an_answer_can_be_parked(tmp_path, monkeypatch):
    answers = [CHANGES, CHANGES]
    w = World(tmp_path, monkeypatch, [("Review", lambda m: answers.pop(0) if answers else "Good.\nVERDICT: PASS")])
    tid = w.card()
    w.until(tid, "review")
    first, said = w.run_of(tid)["id"], len(w.comments(tid))
    move(w, tid, "standby")
    spin(w)
    assert w.task(tid).status == "standby" and len(w.comments(tid)) == said
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Use blue"))
    move(w, tid, "ready")
    w.until(tid, "done")
    assert w.run_of(tid)["id"] == first


def test_a_run_that_ended_just_as_it_was_parked_still_asks(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    w.store.update_run(w.run_of(tid)["id"], lambda r: r.update(status="needs-you"))
    move(w, tid, "standby")
    spin(w, 2)
    assert w.run_of(tid)["status"] == "needs-you" and not any(c.startswith("Paused.") for c in w.comments(tid))
    move(w, tid, "ready")
    w.tick()
    assert w.task(tid).status == "review"


def test_a_parked_card_can_be_archived_and_a_never_started_one_is_quiet(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    move(w, tid, "standby")
    spin(w, 3)
    assert w.comments(tid) == [] and w.store.all("runs") == []
    move(w, tid, "ready")
    w.tick()
    assert w.task(tid).status == "running" and not any(c.startswith("Paused.") for c in w.comments(tid))
    move(w, tid, "standby")
    w.tick()
    w.db(lambda c: kb.archive_task(c, tid))
    w.tick()
    assert w.run_of(tid)["status"] == "stopped" and w.run_of(tid)["card"]["phase"] == "closed"


def test_the_owner_is_told_once_when_an_update_removes_the_column(tmp_path, monkeypatch):
    from hermes_cli import kanban_workflow as kw
    w = World(tmp_path, monkeypatch)
    w.tick()
    assert w.sent == []
    less = kw.Workflow(tuple(c for c in kw.DEFAULT_WORKFLOW if c.key != "standby"), {})
    monkeypatch.setattr(kw, "DEFAULT_WORKFLOW", less)
    w.tick()
    w.tick()
    assert len(w.sent) == 1 and "Standby column is gone" in w.sent[0]


def test_a_step_that_ends_right_after_parking_starts_nothing(busy):
    """The runner looks far more often than the cards are followed."""
    w, tid, go = busy
    move(w, tid, "standby")
    go.set()
    wait(lambda: titles(w.run_of(tid)) == ["Implement"])
    for _ in range(5):
        w.runner.step_once()                                                  # no look at the card in between
        time.sleep(0.02)
    assert len(w.api.calls) == 1
    w.tick()
    move(w, tid, "ready")
    w.until(tid, "done")
    assert len(w.api.calls) == 2 and len(w.store.all("runs")) == 1


def test_parking_waits_for_a_step_that_is_just_starting(busy, monkeypatch):
    """Before the step (nothing starts) or after it (it was at work): never in between."""
    w, tid, go = busy
    run, order = w.run_of(tid), []

    def start():
        t = threading.Thread(target=lambda: (move(w, tid, "standby"), order.append("parked")))
        t.start()
        time.sleep(0.4)
        order.append("started")
        return t
    w.runner.cards.start_step(run, start).join(10)
    assert order == ["started", "parked"]
    assert w.runner.cards.start_step(run, lambda: pytest.fail("parked: must not start")) is False
