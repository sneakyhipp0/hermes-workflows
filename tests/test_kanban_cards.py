"""Workflows on Kanban cards, against Hermes' real Kanban code in a temporary home. No models are called."""
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workflows_v2 import FakeAPI, load, make  # noqa: E402

kb = pytest.importorskip("hermes_cli.kanban_db")
from hermes_cli import kanban_db_boards, kanban_db_connect  # noqa: E402


class World:
    def __init__(self, tmp_path, monkeypatch, replies=()):
        monkeypatch.setenv("HERMES_KANBAN_HOME", str(tmp_path))
        for k in ("HERMES_KANBAN_DB", "HERMES_KANBAN_BOARD", "HERMES_KANBAN_TASK", "HERMES_KANBAN_WORKSPACES_ROOT"):
            monkeypatch.delenv(k, raising=False)
        self.mod = load(tmp_path, monkeypatch)
        assert str(kb.kanban_db_path("default")).lower().startswith(str(tmp_path).lower())   # never the real boards
        self.api = FakeAPI(list(replies))
        self.store, self.runner = make(self.mod, tmp_path, self.api)
        self.settings = {"kanban_cards": True, "kanban_alerts_to": "telegram:1:7"}
        real = self.mod.wf_setting
        monkeypatch.setattr(self.mod, "wf_setting", lambda k, d, p="default": self.settings.get(k, real(k, d, p)))
        self.sent, self.stop_all = [], False
        self.cards = self.runner.cards = self.mod.load_cards(
            self.store, send=lambda target, text: self.sent.append(text), paused=lambda: self.stop_all)
        assert self.cards.problem() == ""
        for tid, extra in (("tiny", {}), ("checked", {"accept_turn": True}), ("signoff", {"approve": True})):
            self.store.put("templates", {
                "id": tid, "name": tid.title(), "version": 1, "mode": "code", "max_rounds": 1, "fixer": "mac-qwen/a",
                "steps": [{"id": "s-1", "kind": "implement", "who": "mac-qwen/a", "required": True, "title": "Implement"},
                          {"id": "s-2", "kind": "review", "who": "openai-codex/b", "required": True, "title": "Review"}],
                **extra})
        self.folder = tmp_path / "project"
        self.folder.mkdir()

    def card(self, workflow="tiny", folder=..., board="default", **kw):
        folder = self.folder if folder is ... else folder
        kw.setdefault("body", "Add a greeting to hello.py and test it.")
        with kanban_db_connect.connect_closing(board=board) as c:
            return kb.create_task(c, title=kw.pop("title", "Greeting"), assignee=f"workflow-{workflow}", board=board,
                                  workspace_kind="dir" if folder else "scratch",
                                  workspace_path=str(folder) if folder else None, **kw)

    def db(self, fn, board="default"):
        with kanban_db_connect.connect_closing(board=board) as c:
            return fn(c)

    def task(self, tid):
        return self.db(lambda c: kb.get_task(c, tid))

    def comments(self, tid):
        return [x.body for x in self.db(lambda c: kb.list_comments(c, tid))]

    def reply(self, tid, text):
        """What `/kanban reopen-review` and the Kanban page do."""
        def go(c):
            if text:
                kb.add_comment(c, tid, "owner", text)
            assert kb.reopen_review_task(c, tid)
        self.db(go)

    def run_of(self, tid):
        return self.cards.linked("default", tid)

    def tick(self):
        self.cards.tick()
        err = self.store.setting("cards_error")
        assert not err, err

    def until(self, tid, status, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            self.runner.step_once()
            self.tick()
            if self.task(tid).status == status and not self.runner.active:
                return self.task(tid)
            time.sleep(0.02)
        raise AssertionError((self.task(tid).status, self.run_of(tid), self.comments(tid)))


CHANGES = "Not yet.\nVERDICT: CHANGES_REQUIRED"


def test_a_card_goes_from_ready_to_done_by_itself(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.until(tid, "done")
    run = w.run_of(tid)
    assert run["status"] == "done" and run["card"]["phase"] == "closed" and run["workspace"] == str(w.folder)
    last = w.db(lambda c: kb.list_runs(c, tid))[-1]
    assert last.outcome == "completed" and "Review" in last.summary
    assert [s["by"] for s in last.metadata["steps"]] == ["a", "b"]
    assert any(c.startswith("First pass") for c in w.comments(tid))
    assert not w.sent
    assert len(w.store.all("runs")) == 1


def test_off_and_paused_take_nothing(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.settings["kanban_cards"] = False
    w.tick()
    w.settings["kanban_cards"], w.stop_all = True, True
    w.tick()
    assert w.task(tid).status == "ready" and not w.store.all("runs")


def test_hermes_pause_holds_the_next_step_of_a_card_only(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    w.stop_all = True
    w.runner.step_once()
    assert not w.api.calls and [e["status"] for e in w.run_of(tid)["executions"]] == ["ready"]
    other = w.mod.new_run(w.store.get("templates", "tiny"), "A run from a chat, not a card.", "", "default", "")
    w.store.put("runs", other)
    w.runner.step_once()
    for t in list(w.runner.active.values()):
        t.join(5)
    assert len(w.api.calls) == 1                         # the chat's run goes on as before
    w.stop_all = False
    w.until(tid, "done")


def test_cards_for_profiles_are_never_touched(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.db(lambda c: kb.create_task(c, title="Normal", body="For a profile, not a workflow.", assignee="someprofile"))
    w.tick()
    assert w.task(tid).status == "ready" and not w.comments(tid) and not w.store.all("runs")


def test_needs_you_goes_to_review_and_one_comment_continues_the_same_run(tmp_path, monkeypatch):
    answers = [CHANGES, CHANGES]
    w = World(tmp_path, monkeypatch, [("Review", lambda m: answers.pop(0) if answers else "Good.\nVERDICT: PASS")])
    tid = w.card()
    w.until(tid, "review")
    first = w.run_of(tid)
    assert first["status"] == "needs-you" and len(w.sent) == 1 and "reopen-review " + tid in w.sent[0]
    w.tick()
    assert len(w.sent) == 1                               # told once
    w.reply(tid, "Use a friendlier greeting")
    w.until(tid, "done")
    run = w.run_of(tid)
    assert run["id"] == first["id"] and len(w.store.all("runs")) == 1
    assert any(e.get("owner_notes") == "Use a friendlier greeting" for e in run["executions"])
    assert w.task(tid).block_recurrences == 0


def test_no_comment_asks_again_after_a_moment(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    w.reply(tid, "")
    w.tick()
    assert w.task(tid).status == "ready"                   # a comment may still be on its way
    w.store.update_run(w.run_of(tid)["id"], lambda r: r["card"].update(ready_seen=time.time() - 60))
    w.tick()
    assert w.task(tid).status == "review" and "without a comment" in w.comments(tid)[-1]
    assert w.run_of(tid)["status"] == "needs-you"


@pytest.mark.parametrize("words,status,rounds", [("approve", "done", 0), ("CHANGES REQUESTED: Approve.", "done", 0),
                                                 ("approve but make it blue", "review", 1)])
def test_only_a_plain_approve_approves(tmp_path, monkeypatch, words, status, rounds):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    w.reply(tid, words)
    w.tick()
    w.until(tid, status)
    assert w.run_of(tid)["round"] == rounds


def test_the_final_check_is_the_owners(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("checked")
    w.until(tid, "review")
    assert w.run_of(tid)["status"] == "done" and "final check is yours" in w.comments(tid)[-1]
    assert "complete " + tid in w.sent[0]
    w.reply(tid, "Say hello in Spanish too")
    w.tick()
    w.until(tid, "review")
    assert w.run_of(tid)["round"] == 1 and len(w.sent) == 2
    w.db(lambda c: kb.complete_task(c, tid))               # moved to Done
    w.tick()
    assert w.run_of(tid)["card"]["phase"] == "closed" and w.task(tid).status == "done"


def test_approved_on_the_workflows_page_finishes_the_card(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    w.mod.approve_run(w.store, w.run_of(tid)["id"], "approve")
    w.tick()
    assert w.task(tid).status == "done"


def test_continued_on_the_workflows_page_brings_the_card_back(tmp_path, monkeypatch):
    answers = [CHANGES, CHANGES]
    w = World(tmp_path, monkeypatch, [("Review", lambda m: answers.pop(0) if answers else "Good.\nVERDICT: PASS")])
    tid = w.card()
    w.until(tid, "review")
    w.mod.continue_run(w.store, w.run_of(tid)["id"], "continue")
    w.tick()
    assert w.task(tid).status == "running"
    w.until(tid, "done")


def test_a_lost_claim_continues_the_same_run(tmp_path, monkeypatch):
    """Hermes was off for longer than the claim lasts: Kanban put the card back to Ready."""
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    rid = w.run_of(tid)["id"]

    def expire(c):
        with kb.write_txn(c):
            c.execute("UPDATE tasks SET claim_expires = 1 WHERE id = ?", (tid,))
        assert kb.release_stale_claims(c) == 1
    w.db(expire)
    assert w.task(tid).status == "ready"
    w.tick()
    assert w.task(tid).status == "running" and w.run_of(tid)["id"] == rid and w.run_of(tid)["status"] == "running"
    w.until(tid, "done")
    assert len(w.store.all("runs")) == 1


@pytest.mark.parametrize("claimed", [False, True])
def test_a_crash_while_taking_a_card_never_makes_a_second_run(tmp_path, monkeypatch, claimed):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    monkeypatch.setattr(w.cards, "sync", lambda rid: None)     # died right after storing the run ...
    w.tick()
    w.cards.__dict__.pop("sync")
    run = w.run_of(tid)
    assert run["status"] == "paused" and run["card"]["phase"] == "new"
    if claimed:                                                # ... or right after claiming the card
        w.db(lambda c: kb.claim_task(c, tid, claimer=run["card"]["lock"]))
    w.tick()
    assert w.run_of(tid)["status"] == "running" and w.task(tid).status == "running"
    w.until(tid, "done")
    assert len(w.store.all("runs")) == 1


def test_a_crash_while_asking_is_finished_once(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    real = w.cards.asked
    w.cards.asked = lambda *a, **k: None                       # died after moving the card to Review
    w.until(tid, "review")
    n = len(w.comments(tid))
    assert w.run_of(tid)["card"]["phase"] == "asking" and not w.sent
    w.cards.asked = real
    w.tick()
    assert w.run_of(tid)["card"]["phase"] == "asked" and len(w.sent) == 1 and len(w.comments(tid)) == n


def test_the_claim_is_renewed(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()

    def soon(c):
        with kb.write_txn(c):
            c.execute("UPDATE tasks SET claim_expires = ? WHERE id = ?", (int(time.time()) + 5, tid))
    w.db(soon)
    w.store.update_run(w.run_of(tid)["id"], lambda r: r["card"].update(renewed_at=0, beat_at=0))
    w.tick()
    t = w.task(tid)
    assert t.claim_expires > time.time() + 600 and t.last_heartbeat_at


def test_archiving_stops_the_run(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    w.db(lambda c: kb.archive_task(c, tid))
    w.tick()
    assert w.run_of(tid)["status"] == "stopped" and w.run_of(tid)["card"]["phase"] == "closed"


def drag(c, tid, status):
    """The Kanban page's own drag, as its backend does it."""
    import importlib
    api = importlib.import_module("plugins.kanban.dashboard.plugin_api")
    assert api._set_status_direct(c, tid, status)


def test_moving_a_running_card_to_todo_stops_it_and_ready_starts_over(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    old = w.run_of(tid)["id"]
    w.db(lambda c: drag(c, tid, "todo"))
    w.tick()
    assert w.run_of(tid)["status"] == "stopped" and "moved" in w.comments(tid)[-1]
    w.db(lambda c: drag(c, tid, "ready"))
    w.tick()
    w.tick()
    assert w.run_of(tid)["id"] != old and w.task(tid).status == "running"


def test_dragging_a_running_card_to_ready_starts_over(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    old = w.run_of(tid)["id"]
    w.db(lambda c: drag(c, tid, "ready"))
    w.tick()
    assert w.store.get("runs", old)["status"] == "stopped" and w.run_of(tid)["id"] != old


def test_stopping_the_run_moves_the_card_to_review(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    old = w.run_of(tid)["id"]
    w.mod.stop_run(old)
    w.tick()
    assert w.task(tid).status == "review" and "stopped" in w.comments(tid)[-1] and not w.sent
    w.reply(tid, "")
    w.tick()
    w.tick()
    assert w.run_of(tid)["id"] != old and w.task(tid).status == "running"


def test_one_card_at_a_time_highest_priority_first(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    (tmp_path / "other").mkdir()
    low, high = w.card(title="Low"), w.card(title="High", priority=5, folder=tmp_path / "other")
    w.tick()
    assert (w.task(low).status, w.task(high).status) == ("ready", "running")
    w.until(high, "done")
    w.until(low, "done")


def test_never_two_runs_in_one_folder(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    chat = w.mod.new_run(w.store.get("templates", "tiny"), "A run started from a chat.", str(w.folder), "default", "s1")
    chat["status"] = "needs-you"
    w.store.put("runs", chat)
    tid = w.card()
    w.tick()
    w.tick()
    assert w.task(tid).status == "ready" and len([c for c in w.comments(tid) if "Not started yet" in c]) == 1
    assert len(w.sent) == 1
    w.mod.stop_run(chat["id"])
    w.until(tid, "done")


def test_a_card_without_a_folder_asks_and_takes_it_from_the_comment(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card(folder=None)
    w.tick()
    assert w.task(tid).status == "review" and "folder" in w.comments(tid)[-1] and len(w.sent) == 1
    assert not w.store.all("runs")
    w.reply(tid, f"folder: {w.folder}")
    w.until(tid, "done")
    assert w.run_of(tid)["workspace"] == str(w.folder)


def test_the_boards_folder_is_used_when_the_card_has_none(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    kanban_db_boards.write_board_metadata("default", default_workdir=str(w.folder))
    tid = w.card(folder=None)
    w.tick()
    assert w.run_of(tid)["workspace"] == str(w.folder)


def test_unknown_workflows_and_second_parts_ask(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.store.put("templates", {**w.store.get("templates", "tiny"), "id": "render", "name": "Render", "part_of": "keys"})
    a, b = w.card("nope"), w.card("render")
    w.tick()
    assert "no workflow with that name" in w.comments(a)[-1] and "starts by itself" in w.comments(b)[-1]
    assert not w.store.all("runs")


def test_a_waiting_card_starts_next_and_gets_the_first_ones_result(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, [("Implement", "Built the greeting module.\nSTATUS: DONE")])
    first = w.card(title="First")
    second = w.card(title="Second", parents=[first])
    assert w.task(second).status == "todo"
    w.until(first, "done")
    w.until(second, "done")
    task = w.run_of(second)["task"]
    assert "Built the greeting module" in task and "<<<EARLIER" in task and first in task


def test_the_form_makes_a_whole_card(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    (tmp_path / "profiles" / "grassy").mkdir(parents=True)
    (tmp_path / "profiles" / "grassy" / "config.yaml").write_text("{}")
    out = w.mod.kanban_overview()
    assert out["enabled"] and out["problem"] == "" and out["profiles"] == ["default", "grassy"]
    parent = w.card(title="Before")
    made = w.mod.kanban_create_card({"board": "default", "template_id": "tiny", "title": "New one", "chat_profile": "grassy",
                                     "task": "Make the footer show the phone number.", "folder": str(w.folder),
                                     "priority": 3, "waits_on": [parent]})
    t = w.task(made["id"])
    assert (t.assignee, t.priority, t.status, t.workspace_path) == ("workflow-tiny", 3, "todo", str(w.folder))
    assert {c["id"] for c in w.mod.kanban_open_cards("default")} == {parent, made["id"]}
    w.until(made["id"], "done")
    run = w.run_of(made["id"])
    assert run["profile"] == "grassy" and "Workflow profile" not in run["task"]


@pytest.mark.parametrize("change,says", [({"title": ""}, "title"), ({"task": "short"}, "Describe"), ({"folder": ""}, "folder"),
                                         ({"folder": "C:/no/such/place"}, "doesn't exist"), ({"chat_profile": "x"}, "profile"),
                                         ({"template_id": "zz"}, "workflow"), ({"board": "zz"}, "board"),
                                         ({"waits_on": ["t_x"]}, "no longer exists")])
def test_the_form_says_what_is_wrong(tmp_path, monkeypatch, change, says):
    w = World(tmp_path, monkeypatch)
    body = {"board": "default", "template_id": "tiny", "title": "T", "task": "A long enough task.", "folder": str(w.folder)}
    with pytest.raises(w.mod.HTTPException) as e:
        w.mod.kanban_create_card({**body, **change})
    assert says in e.value.detail
    assert not w.mod.kanban_open_cards("default")


def test_a_message_that_cannot_be_sent_is_retried_then_reported(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tries = []
    w.cards.send = lambda target, text: tries.append(1) or "no connection"
    w.cards.tell("k", "hello")
    for _ in range(8):
        w.cards.deliver()
        w.store.update_setting("card_messages", lambda b: {**b, "wait": [{**m, "at": 0} for m in b["wait"]]})
    assert len(tries) == 5
    assert any("could not be sent" in i["text"] for i in w.mod.health(w.store, None, True)["items"])


def test_a_changed_kanban_turns_the_feature_off(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    monkeypatch.setattr(kb, "request_review", lambda conn, task_id: None)
    cards = w.mod.load_cards(w.store)
    assert "request_review no longer takes" in cards.problem()
    tid = w.card()
    cards.tick()
    assert w.task(tid).status == "ready"


def test_a_run_of_an_open_card_cannot_be_deleted(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    with pytest.raises(w.mod.HTTPException):
        w.mod.delete_run(w.run_of(tid)["id"])
    assert w.mod.list_runs()[0]["card"]["task"] == tid


def expire(w, tid):
    def go(c):
        with kb.write_txn(c):
            c.execute("UPDATE tasks SET claim_expires = 1 WHERE id = ?", (tid,))
        kb.release_stale_claims(c, failure_limit=2)
    w.db(go)


def test_losing_the_claim_again_and_again_never_stops_the_run(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    rid, seen = w.run_of(tid)["id"], []
    for _ in range(5):
        expire(w, tid)
        seen.append(w.task(tid).status)
        w.tick()
        assert w.task(tid).status == "running" and w.run_of(tid)["status"] == "running"
    assert "blocked" in seen
    w.until(tid, "done")
    assert w.run_of(tid)["id"] == rid


def test_a_removed_board_frees_the_slot(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    kanban_db_boards.create_board("extra")
    tid = w.card(board="extra")
    w.tick()
    assert w.cards.linked("extra", tid)["status"] == "running"
    kanban_db_boards.remove_board("extra")
    w.tick()
    run = w.cards.linked("extra", tid)
    assert run["status"] == "stopped" and run["card"]["phase"] == "closed"
    w.until(w.card(), "done")


def test_a_wrong_workflow_name_is_fixed_by_reassigning(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("nope")
    w.tick()
    w.db(lambda c: kb.assign_task(c, tid, "workflow-tiny"))
    w.reply(tid, "")
    w.until(tid, "done")


def test_an_earlier_profile_reviewer_does_not_get_the_card(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.db(lambda c: kb.create_task(c, title="T", body="A long enough task here.", assignee="maker",
                                        workspace_kind="dir", workspace_path=str(w.folder)))

    def earlier(c):
        a = kb.claim_task(c, tid)
        assert kb.request_review(c, tid, reviewer="checker", expected_run_id=a.current_run_id)
        kb.claim_review_task(c, tid)
        assert kb.request_changes(c, tid, reason="again")[0]
        assert kb.assign_task(c, tid, "workflow-signoff")
    w.db(earlier)
    w.until(tid, "review")
    w.tick()
    assert w.task(tid).assignee == "workflow-signoff" and w.run_of(tid)["status"] == "needs-you"


def test_a_card_moved_to_todo_does_not_start_again_by_itself(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    w.db(lambda c: drag(c, tid, "todo"))
    w.tick()
    w.db(kb.recompute_ready)
    assert w.task(tid).status == "ready"
    w.tick()
    w.tick()
    assert w.task(tid).status == "review" and len(w.store.all("runs")) == 1 and len(w.sent) == 1
    w.reply(tid, "")
    w.until(tid, "done")
    assert len(w.store.all("runs")) == 2


def test_kanbans_own_note_is_not_an_answer(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    w.db(lambda c: kb.add_comment(c, tid, "dashboard", "Invalidated: ancestor t_12345678 was reopened"))
    w.reply(tid, "approve")
    w.tick()
    assert w.task(tid).status == "done"


def test_a_path_in_a_comment_does_not_change_the_folder(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    (tmp_path / "old").mkdir()
    a = w.card()
    w.db(lambda c: kb.add_comment(c, a, "owner", f"Copy the look from:\n{tmp_path / 'old'}"))
    w.until(a, "done")
    assert w.run_of(a)["workspace"] == str(w.folder)
    b = w.card()
    w.db(lambda c: kb.add_comment(c, b, "owner", f"Folder: {tmp_path / 'old'}"))
    w.until(b, "done")
    assert w.run_of(b)["workspace"] == str(tmp_path / "old")


def test_a_real_profile_with_such_a_name_keeps_its_cards(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    (tmp_path / "profiles" / "workflow-tiny").mkdir(parents=True)
    tid = w.card()
    w.tick()
    assert w.task(tid).status == "ready" and not w.comments(tid)


def test_approved_on_the_page_while_the_card_is_in_ready(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    w.reply(tid, "")
    w.mod.approve_run(w.store, w.run_of(tid)["id"], "approve")
    w.tick()
    assert w.task(tid).status == "done"


def test_a_comment_while_running_reaches_the_steps(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, [("Review", lambda m: "Good.\nVERDICT: PASS" if "Also make it blue" in m else CHANGES)])
    tid = w.card()
    w.tick()
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Also make it blue"))
    w.tick()
    w.tick()
    assert w.run_of(tid)["amendments"] == ["Also make it blue"] and w.comments(tid)[-1].startswith("Noted.")
    w.until(tid, "done")
    assert w.run_of(tid)["round"] == 0                   # the first check already knew it


def test_approve_with_another_comment_asks_which(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    w.until(tid, "review")
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Looks great"))
    w.reply(tid, "approve")
    w.tick()
    assert w.task(tid).status == "review" and w.run_of(tid)["round"] == 0
    w.reply(tid, "approve")
    w.tick()
    assert w.task(tid).status == "done"


@pytest.mark.parametrize("workflow", ["tiny", "signoff"])
def test_a_comment_just_before_the_end_is_not_lost(tmp_path, monkeypatch, workflow):
    w = World(tmp_path, monkeypatch)
    tid = w.card(workflow)
    w.tick()
    end = time.time() + 10
    while w.run_of(tid)["status"] == "running" and time.time() < end:
        w.runner.step_once()
        time.sleep(0.02)
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Make it blue too"))
    w.tick()
    assert w.task(tid).status == "review" and "> Make it blue too" in w.comments(tid)[-1]
    w.reply(tid, "")
    w.tick()
    assert w.task(tid).status == "ready"                   # still waits for an answer
    w.db(lambda c: kb.add_comment(c, tid, "owner", "approve"))
    w.tick()
    assert w.task(tid).status == "done" and w.run_of(tid)["round"] == 0


def test_a_quick_move_to_todo_still_stops_the_run(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    w.db(lambda c: (drag(c, tid, "todo"), kb.recompute_ready(c)))
    assert w.task(tid).status == "ready"
    w.tick()
    assert w.task(tid).status == "review" and w.run_of(tid)["status"] == "stopped" and len(w.sent) == 1


def test_kanban_retrying_a_given_up_card_continues_the_run(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()

    def events(c):
        with kb.write_txn(c):
            c.execute("UPDATE tasks SET status='ready', claim_lock=NULL, claim_expires=NULL WHERE id=?", (tid,))
            kb._append_event(c, tid, "gave_up", None)
            kb._append_event(c, tid, "promoted", None)
    w.db(events)
    w.tick()
    assert w.task(tid).status == "running" and w.run_of(tid)["status"] == "running"


def test_stop_on_a_running_card_stops_it(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Stop."))
    w.tick()
    assert w.task(tid).status == "review" and w.run_of(tid)["status"] == "stopped" and not w.run_of(tid).get("amendments")


def test_an_answer_given_during_a_crash_is_kept(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card("signoff")
    real = w.cards.asked
    w.cards.asked = lambda *a, **k: None
    w.until(tid, "review")
    w.cards.asked = real
    n = len(w.comments(tid))
    w.db(lambda c: kb.add_comment(c, tid, "owner", "approve"))
    w.tick()
    assert len(w.comments(tid)) == n + 1
    w.reply(tid, "")
    w.tick()
    assert w.task(tid).status == "done"


@pytest.mark.parametrize("workflow", ["signoff", "checked", "nope"])
def test_the_commands_in_the_message_work_as_written(tmp_path, monkeypatch, workflow):
    """Run through the parser that Telegram's /kanban uses."""
    from hermes_cli.kanban import run_slash
    w = World(tmp_path, monkeypatch)
    tid = w.card(workflow)
    w.until(tid, "review")
    line = next(x for x in w.sent[0].splitlines() if "reopen-review" in x)
    command = line[line.index("/kanban ") + len("/kanban "):]
    out = run_slash(command)
    assert "Reopened " + tid in out and "cannot" not in out, out
    assert w.task(tid).status == "ready" and w.comments(tid)[-1].startswith("CHANGES REQUESTED: ")
    if workflow == "checked":
        w.until(tid, "review")
        line = next(x for x in w.sent[-1].splitlines() if x.startswith("Accept: "))
        run_slash(line.split("/kanban ", 1)[1])
        w.tick()
        assert w.task(tid).status == "done" and w.run_of(tid)["card"]["phase"] == "closed"


# ---------------------------------------------------------------- pictures and video

def media_world(tmp_path, monkeypatch, replies=(), names=("picture.png",), final=(), newest=None):
    """`film` (video), `pics` (pictures), and `keys` + `render` (two parts). Create steps really write their files."""
    made = []

    def create(message):
        run = next(r for r in w.store.all("runs") if any(e["status"] == "running" for e in r["executions"])
                   and r["mode"] == "media" and r["workspace"] in message)
        out, lines = Path(run["workspace"]), []
        for n in names:
            (out / n).write_bytes(f"{n} {len(made)}".encode())
            lines.append(f"FILE: {out / n}")
        lines += [f"FINAL: {out / n}" for n in final]
        for n in names:
            os.utime(out / n, (time.time() - (0 if n == newest else 60),) * 2)
        made.append(run["id"])
        return "Made it.\n" + "\n".join(lines) + "\nSTATUS: DONE"
    w = World(tmp_path, monkeypatch, [*replies, ("Create", create), ("Your changes", create), ("Fix", create)])
    w.made = made
    steps = [{"id": "s-1", "kind": "implement", "who": "openai-codex/a", "required": True, "title": "Create"},
             {"id": "s-2", "kind": "review", "who": "openai-codex/b", "required": True, "title": "Look"}]
    for tid, extra in (("film", {"mac_render": True}), ("pics", {}), ("keys", {"approve": True, "next": "render"}),
                       ("render", {"part_of": "keys", "mac_render": True})):
        w.store.put("templates", {"id": tid, "name": tid.title(), "version": 1, "mode": "media", "max_rounds": 1,
                                  "fixer": "openai-codex/a", "steps": steps, **extra})
    return w


def attached(w, tid):
    return [a.filename for a in w.db(lambda c: kb.list_attachments(c, tid))]


def busy_coding(w, **kw):
    """A coding run from a chat that is working."""
    run = w.mod.new_run(w.store.get("templates", "tiny"), "x", str(w.folder), "default", "chat-1")
    run["executions"] = [{"id": "x-1", "kind": "implement", "who": "mac-qwen/a", "title": "Implement", "required": True,
                          "round": 0, "status": "running", "started_at": time.time(), "runner": w.runner.owner, **kw}]
    run["phase"] = "implement"
    w.store.put("runs", run)
    return run


@pytest.mark.parametrize("workflow", ["film", "pics"])
def test_a_media_card_needs_no_folder_and_the_owner_looks(tmp_path, monkeypatch, workflow):
    w = media_world(tmp_path, monkeypatch, names=("picture.png", "notes.txt", "secret.env"))
    tid = w.card(workflow, folder=None)
    w.until(tid, "review")
    run = w.run_of(tid)
    assert Path(run["workspace"]).parent == tmp_path / "media" and run["status"] == "done"
    assert attached(w, tid) == ["picture.png"]                    # only pictures, video and sound leave the folder
    assert "Files (attached to this card):\n- picture.png\n" in w.comments(tid)[-1]
    w.tick()
    assert [m for m in w.sent if m.startswith("MEDIA:")] == [f"MEDIA:{Path(run['workspace']) / 'picture.png'}"]
    w.reply(tid, "approve")
    w.until(tid, "done")
    assert len(w.made) == 1 and len(w.store.all("runs")) == 1


VIDEO_FILES = ("start.png", "raw.mp4", "cut.mp4", "sound.mp4")


@pytest.mark.parametrize("final, shown", [
    (("sound.mp4",), ["sound.mp4"]),                              # what the step named
    (("sound.mp4", "cut.mp4"), ["sound.mp4", "cut.mp4"]),         # the task asked for two versions
    ((), ["raw.mp4"]),                                            # nothing named: the newest video
    (("gone.mp4", "notes.txt"), ["raw.mp4"]),                     # nothing usable named
])
def test_a_video_card_shows_only_the_finished_clip(tmp_path, monkeypatch, final, shown):
    w = media_world(tmp_path, monkeypatch, names=VIDEO_FILES, final=final, newest="raw.mp4")
    tid = w.card("film", folder=None)
    w.until(tid, "review")
    run = w.run_of(tid)
    assert attached(w, tid) == shown
    assert "Earlier versions and working files are in " + run["workspace"] in w.comments(tid)[-1]
    for _ in range(3):
        w.tick()
    assert [m for m in w.sent if m.startswith("MEDIA:")] == [f"MEDIA:{Path(run['workspace']) / n}" for n in shown]
    assert len(w.mod.deliverables(run)) == 4                      # the checks still see every file


def test_a_picture_card_shows_every_picture_when_none_is_named(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch, names=("a.png", "b.png", "c.png"))
    tid = w.card("pics", folder=None)
    w.until(tid, "review")
    assert attached(w, tid) == ["a.png", "b.png", "c.png"]


def test_final_lines_are_read_like_file_lines(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    text = ("FILE: C:/o/a.mp4\n**FINAL:** `C:/o/b c.mp4`\n- FINAL: C:/o/d.mp4\nFINAL: later\nFINAL: C:/o/d.mp4\n"
            "STATUS: DONE")
    assert w.mod.final_lines(text) == ["C:/o/b c.mp4", "C:/o/d.mp4"] and w.mod.file_lines(text) == ["C:/o/a.mp4"]


def test_changes_make_a_new_version_beside_the_old(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("pics", folder=None)
    w.until(tid, "review")
    w.reply(tid, "Make the sky warmer.")
    w.until(tid, "review")
    assert attached(w, tid) == ["picture.png", "round1-picture.png"] and len(w.made) == 2


def test_the_cards_own_results_are_not_references_for_a_new_run(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("pics", folder=None)
    w.db(lambda c: kb.store_attachment_bytes(c, tid, "ref.png", b"x", uploaded_by="owner"))
    w.db(lambda c: kb.store_attachment_bytes(c, tid, "old.png", b"x", uploaded_by="workflows"))
    w.tick()
    assert "ref.png" in w.run_of(tid)["task"] and "old.png" not in w.run_of(tid)["task"]


def test_a_named_folder_is_only_for_reference(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("pics")
    w.until(tid, "review")
    run = w.run_of(tid)
    assert run["workspace"] != str(w.folder) and str(w.folder) in run["task"]


@pytest.mark.parametrize("words,picks", [("approve: 1B, 2A", "1B, 2A"), ("approve", "approved as it is")])
def test_two_parts_stay_on_one_card(tmp_path, monkeypatch, words, picks):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    first = w.run_of(tid)
    assert "Part 1 is ready" in w.comments(tid)[-1] and first["awaiting"] == "approval"
    w.reply(tid, words)
    w.until(tid, "review")
    second = w.run_of(tid)
    assert second["parent_run"] == first["id"] and second["status"] == "done" and picks in second["task"]
    assert second["workspace"] == first["workspace"] and len(w.made) == 2
    assert w.store.get("runs", first["id"])["card"]["phase"] == "closed"
    w.reply(tid, "approve")
    w.until(tid, "done")
    assert len(w.store.all("runs")) == 2


def test_changes_to_part_one_do_not_start_part_two(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    w.reply(tid, "Shot 2 needs a wider view.")
    w.until(tid, "review")
    assert len(w.store.all("runs")) == 1 and w.run_of(tid)["awaiting"] == "approval" and w.run_of(tid)["round"] == 1


def test_approve_but_never_starts_part_two(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    w.tick()
    assert any("approve: your picks" in m and " complete " not in m for m in w.sent)      # Done would end it without a video
    w.reply(tid, "approve but make shot 2 wider")
    w.tick(), w.tick()
    assert w.task(tid).status == "review" and "not started" in w.comments(tid)[-1] and len(w.store.all("runs")) == 1


def test_part_one_approved_on_the_workflows_page(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    w.mod.approve_run(w.store, w.run_of(tid)["id"], "approve", "1A")
    w.tick()
    assert w.task(tid).status == "running"
    w.until(tid, "review")
    assert w.run_of(tid)["parent_run"] and len(w.store.all("runs")) == 2


def test_part_one_moved_to_done_never_starts_part_two(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    w.db(lambda c: kb.complete_task(c, tid, summary="enough"))
    w.tick()
    assert len(w.store.all("runs")) == 1 and w.run_of(tid)["card"]["phase"] == "closed"


def test_part_two_waits_for_coding_and_now_starts_it(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    busy_coding(w)
    w.reply(tid, "approve: 1A")
    w.tick(), w.tick()
    second = w.run_of(tid)
    assert second["parent_run"] and second["status"] == "paused" and w.task(tid).status == "ready"
    assert [c for c in w.comments(tid) if "coding work goes first" in c] and len(w.made) == 1
    w.db(lambda c: kb.add_comment(c, tid, "owner", "now"))
    w.tick()
    assert w.task(tid).status == "running" and w.run_of(tid)["status"] == "running"


def test_a_video_waits_for_coding_and_now_starts_it(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    busy_coding(w)
    tid = w.card("film", folder=None)
    w.tick(), w.tick()
    assert not w.run_of(tid) and len([c for c in w.comments(tid) if "coding work goes first" in c]) == 1
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Now!"))
    w.tick()
    run = w.run_of(tid)
    assert run and run["card"]["now"] and "Now!" not in run["task"]


def test_pictures_run_beside_a_coding_card(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    code, pics, more = w.card("tiny"), w.card("pics", folder=None), w.card("pics", folder=None)
    w.tick(), w.tick(), w.tick()
    assert w.task(code).status == "running"
    assert sorted([w.task(pics).status, w.task(more).status]) == ["ready", "running"]


def test_coding_is_taken_before_an_older_video(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    film = w.card("film", folder=None, priority=9)
    code = w.card("tiny")
    w.tick()
    assert w.task(code).status == "running" and w.task(film).status == "ready"


def test_now_moves_only_a_single_waiting_video(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    lines, posted = [], []

    class Answer:
        def __init__(self, d): self.d = d
        def read(self): return w.mod.json.dumps(self.d).encode()
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout=0):
        if isinstance(req, str):
            return Answer({"line": lines})
        posted.append(req.full_url)
        return Answer({"next": {"pid": 1}})
    monkeypatch.setattr(w.mod.urllib.request, "urlopen", urlopen)
    url = "http://mac/gate/status"
    assert not w.mod.video_now(url) and not w.mod.video_now(None) and not w.mod.video_now("http://other/x")
    lines[:] = [{"kind": "video"}, {"kind": "video"}]
    assert not w.mod.video_now(url) and not posted
    lines[:] = [{"kind": "qwen"}, {"kind": "video"}]
    assert w.mod.video_now(url) and posted == ["http://mac/gate/video/now"]


def lost_card(w, monkeypatch, lost):
    tid = w.card("film", folder=None)
    w.until(tid, "review")
    monkeypatch.setattr(w.mod, "lost_renders", lambda run: list(lost))
    monkeypatch.setattr(w.mod, "acknowledge_lost_renders", lambda run: lost.clear())
    return tid


def test_a_lost_render_is_never_started_twice_unasked(tmp_path, monkeypatch):
    lost, tries = ["job 1, its process on this PC is gone"], []

    def create(_message):
        tries.append(1)
        return "Stopped.\nSTATUS: BLOCKED - lost the render" if len(tries) == 1 else "ok\nSTATUS: DONE"
    w = media_world(tmp_path, monkeypatch, [("Create", create)])
    tid = lost_card(w, monkeypatch, lost)
    assert w.run_of(tid)["status"] == "needs-you"
    w.reply(tid, "continue")
    for _ in range(4):
        w.runner.step_once(), w.tick()
    assert len(tries) == 1 and w.task(tid).status == "review" and "checked" in w.comments(tid)[-1]
    w.reply(tid, "checked")
    w.until(tid, "review")
    assert len(tries) == 2


# ---------------------------------------------------------------- permission questions

class Asking:
    """Hermes' side of a permission question."""

    def __init__(self, w, monkeypatch):
        self.q, self.answers = {"id": "p1", "command": "rm -rf build", "why": "deletes a folder", "left": 290,
                                "run": "gw-1", "generation": 3}, []
        monkeypatch.setattr(w.mod.API, "pending_permission", lambda profile, run: self.q, raising=False)
        monkeypatch.setattr(w.mod.API, "answer_permission", self.answer, raising=False)

    def answer(self, profile, q, choice):
        self.answers.append((q["id"], choice))
        self.q = None


def asking_card(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    tid = w.card()
    w.tick()
    run = w.run_of(tid)

    def fn(r):
        e = w.mod.add_exec(r, "implement", "mac-qwen/a", "Implement", True)
        r["phase"] = "implement"
        e.update(status="running", gw_run="gw-1", started_at=time.time(), runner=w.runner.owner)
    w.store.update_run(run["id"], fn)
    return w, tid, Asking(w, monkeypatch)


@pytest.mark.parametrize("word,choice", [("allow", "once"), ("Approve.", "once"), ("deny", "deny"), ("no", "deny")])
def test_a_permission_question_is_answered_from_the_card(tmp_path, monkeypatch, word, choice):
    w, tid, hermes = asking_card(tmp_path, monkeypatch)
    w.db(lambda c: kb.add_comment(c, tid, "owner", "allow"))      # before the question: never an answer to it
    w.tick(), w.tick()
    assert "rm -rf build" in w.comments(tid)[-1] or "rm -rf build" in w.comments(tid)[-2]
    assert len([m for m in w.sent if "Permission needed" in m and tid in m]) == 1 and hermes.answers == []
    w.db(lambda c: kb.add_comment(c, tid, "owner", word))
    w.tick(), w.tick()
    assert hermes.answers == [("p1", choice)] and w.task(tid).status == "running"
    assert w.run_of(tid)["card"]["permission"] is None


@pytest.mark.parametrize("pressed,comment,choice", [("allow", "", "once"), ("deny", "", "deny"), ("allow", "deny", "deny")])
def test_a_pressed_button_answers_that_question_only(tmp_path, monkeypatch, pressed, comment, choice):
    w, tid, hermes = asking_card(tmp_path, monkeypatch)
    w.tick()
    first = dict(hermes.q)
    if comment:
        w.db(lambda c: kb.add_comment(c, tid, "owner", comment))
    w.store.setting("card_permission:p1", pressed)
    w.tick()
    assert hermes.answers == [("p1", choice)]
    hermes.q = {**first, "id": "p2"}
    w.tick(), w.tick()
    assert len(hermes.answers) == 1


def test_an_answer_counts_for_one_question_only(tmp_path, monkeypatch):
    w, tid, hermes = asking_card(tmp_path, monkeypatch)
    w.tick()
    first = dict(hermes.q)
    w.db(lambda c: kb.add_comment(c, tid, "owner", "allow"))
    w.tick()
    hermes.q = {**first, "id": "p2", "command": "format D:"}
    w.tick(), w.tick()
    assert hermes.answers == [("p1", "once")] and "format D:" in w.comments(tid)[-1]


def test_an_answer_that_comes_too_late_is_not_an_instruction(tmp_path, monkeypatch):
    w, tid, hermes = asking_card(tmp_path, monkeypatch)
    w.tick()
    hermes.q = None
    w.db(lambda c: kb.add_comment(c, tid, "owner", "allow"))
    w.tick(), w.tick()
    assert hermes.answers == [] and not w.run_of(tid).get("amendments")


@pytest.mark.parametrize("status,body", [
    ({"pending_controls": [{"kind": "clarify", "prompt_id": "c"}, {"kind": "approval", "prompt_id": "p", "command": "x",
                                                                   "execution_generation": 4, "remaining_s": 9}]},
     {"request_id": "p", "choice": "once", "execution_generation": 4}),
    ({"approval": {"request_id": "r", "command": "x", "description": "d"}}, {"request_id": "r", "choice": "once"})])
def test_both_forms_of_hermes_permission_question(tmp_path, monkeypatch, status, body):
    w = World(tmp_path, monkeypatch)
    api, calls = w.mod.HermesAPI(), []
    monkeypatch.setattr(api, "run_status", lambda p, r: {"status": "waiting_for_approval", **status})
    monkeypatch.setattr(api, "_call", lambda *a, **k: calls.append(a))
    q = api.pending_permission("default", "gw-1")
    api.answer_permission("default", q, "once")
    assert calls[0][1].endswith("/v1/runs/gw-1/approval") and calls[0][2] == body
    with pytest.raises(ValueError):
        api.answer_permission("default", q, "always")
    monkeypatch.setattr(api, "run_status", lambda p, r: {"status": "running", **status})
    assert api.pending_permission("default", "gw-1") is None


# ---------------------------------------------------------------- hand-offs, waiting and doubt (found in review)

def add(w, tid, text):
    w.db(lambda c: kb.add_comment(c, tid, "owner", text))


def part_two_waits(tmp_path, monkeypatch):
    """Part 1 approved on the card while coding work runs: part 2 waits."""
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    code = busy_coding(w)
    w.reply(tid, "approve: 1A")
    w.tick()
    run = w.run_of(tid)
    assert run["parent_run"] and run["status"] == "paused" and w.task(tid).status == "ready"

    def coding_ends():
        w.store.update_run(code["id"], lambda r: (r.update(status="stopped"), r["executions"][0].update(status="done")))
    return w, tid, coding_ends


@pytest.mark.parametrize("coding", [False, True])
def test_part_one_approved_on_the_page_before_the_card_moved(tmp_path, monkeypatch, coding):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.tick()
    end = time.time() + 10
    while w.run_of(tid)["status"] != "needs-you" and time.time() < end:
        w.runner.step_once(), time.sleep(0.02)
    if coding:
        code = busy_coding(w)
    w.mod.approve_run(w.store, w.run_of(tid)["id"], "approve", "1A")
    w.tick(), w.tick()
    run = w.run_of(tid)
    assert run["parent_run"] and w.task(tid).status == "running" and len([r for r in w.store.all("runs") if r.get("card")]) == 2
    if coding:
        assert run["status"] == "paused" and len(w.made) == 1
        w.store.update_run(code["id"], lambda r: (r.update(status="stopped"), r["executions"][0].update(status="done")))
    w.until(tid, "review")
    assert len(w.made) == 2 and w.run_of(tid)["id"] == run["id"]


def test_part_one_approved_on_the_page_while_the_question_is_posted(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    real, once = w.cards.attach, []

    def attach(conn, run, task):
        out = real(conn, run, task)
        if not once:
            once.append(run["id"])
            w.mod.approve_run(w.store, run["id"], "approve", "1A")
        return out
    w.cards.attach = attach
    w.until(tid, "review")
    assert w.run_of(tid)["parent_run"] == once[0] and len(w.made) == 2
    assert w.store.get("runs", once[0])["card"]["phase"] == "closed"
    assert not [c for c in w.comments(tid) if "Part 1 is ready" in c]


@pytest.mark.parametrize("text", ["stop", "wait, not yet"])
def test_a_waiting_part_two_listens(tmp_path, monkeypatch, text):
    w, tid, coding_ends = part_two_waits(tmp_path, monkeypatch)
    add(w, tid, text)
    w.tick()
    coding_ends()
    for _ in range(3):
        w.tick(), w.runner.step_once()
    assert len(w.made) == 1 and w.task(tid).status == "review"


def test_a_correction_reaches_the_waiting_part_two(tmp_path, monkeypatch):
    w, tid, coding_ends = part_two_waits(tmp_path, monkeypatch)
    add(w, tid, "Use option B for shot 1 instead.")
    coding_ends()
    w.until(tid, "review")
    assert len(w.made) == 2 and any("option B for shot 1 instead" in c[2] for c in w.api.calls)


@pytest.mark.parametrize("column", ["review", "todo"])
def test_a_waiting_part_two_can_be_put_on_hold(tmp_path, monkeypatch, column):
    w, tid, coding_ends = part_two_waits(tmp_path, monkeypatch)
    w.db(lambda c: drag(c, tid, column))
    w.tick()
    coding_ends()
    for _ in range(3):
        w.tick(), w.runner.step_once()
    assert len(w.made) == 1 and w.run_of(tid)["status"] == "paused"
    add(w, tid, "continue")
    w.db(lambda c: drag(c, tid, "ready")) if w.task(tid).status != "ready" else None
    w.until(tid, "review")
    assert len(w.made) == 2 and len([r for r in w.store.all("runs") if r.get("card")]) == 2      # part 1 not made again


def test_deleting_part_one_keeps_part_two(tmp_path, monkeypatch):
    w, tid, coding_ends = part_two_waits(tmp_path, monkeypatch)
    run = w.run_of(tid)
    w.mod.delete_run(run["parent_run"])
    w.tick()
    assert w.run_of(tid)["id"] == run["id"] and len([r for r in w.store.all("runs") if r.get("card")]) == 1


@pytest.mark.parametrize("words", ["approve? No, redo shot 2", "approve with changes: make shot 2 wider", "approve: no",
                                   "approve later", "approved, but 2 is dark"])
def test_a_doubtful_approval_asks(tmp_path, monkeypatch, words):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    w.reply(tid, words)
    w.tick()
    assert w.task(tid).status == "review" and len(w.store.all("runs")) == 1 and "not started" in w.comments(tid)[-1]


@pytest.mark.parametrize("text,ok", [("1B, 2A", True), ("shot 1 option B, shot 2 option A", True), ("shot1_b.png please", True),
                                     ("", True), ("the second one for shot 3", True), ("no", False), ("1B?", False),
                                     ("redo 2", False)])
def test_what_counts_as_picks(tmp_path, monkeypatch, text, ok):
    assert World(tmp_path, monkeypatch).cards.only_picks(text) is ok


def test_picks_beside_another_comment_ask(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    add(w, tid, "Nice work.")
    w.reply(tid, "approve: 1B, 2A")
    w.tick()
    assert w.task(tid).status == "review" and w.run_of(tid)["round"] == 0 and len(w.store.all("runs")) == 1


def test_changes_wait_for_the_other_pictures_card(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("keys", folder=None)
    w.until(tid, "review")
    other = w.card("pics", folder=None)
    w.tick()
    w.reply(tid, "Shot 2 wider")
    w.tick()
    assert w.task(other).status == "running" and w.task(tid).status == "ready" and w.run_of(tid)["round"] == 0
    w.until(tid, "review")
    assert w.run_of(tid)["round"] == 1


def test_a_videos_changes_wait_for_coding_but_accepting_does_not(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("film", folder=None)
    w.until(tid, "review")
    busy_coding(w)
    w.reply(tid, "Slower camera")
    w.tick(), w.tick()
    assert w.run_of(tid)["round"] == 0 and w.task(tid).status == "ready"
    add(w, tid, "now")
    w.tick()
    assert w.run_of(tid)["round"] == 1 and w.task(tid).status == "running"


def test_accepting_a_video_never_waits(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("film", folder=None)
    w.until(tid, "review")
    busy_coding(w)
    w.reply(tid, "approve")
    w.tick()
    assert w.task(tid).status == "done"


@pytest.mark.parametrize("step,waits", [({"status": "done"}, True), ({"status": "ready"}, True),
                                        ({"status": "ready", "not_before": time.time() + 999}, False)])
def test_coding_between_two_steps_still_goes_first(tmp_path, monkeypatch, step, waits):
    w = media_world(tmp_path, monkeypatch)
    busy_coding(w, **step)
    tid = w.card("film", folder=None)
    w.tick()
    assert (w.run_of(tid) is None) is waits


def test_checked_is_refused_while_the_render_runs(tmp_path, monkeypatch):
    lost, tries = ["job 1, still running"], []
    w = media_world(tmp_path, monkeypatch, [("Create", lambda m: tries.append(1) or "x\nSTATUS: BLOCKED - lost")])
    tid = lost_card(w, monkeypatch, lost)
    w.reply(tid, "checked")
    w.tick(), w.runner.step_once()
    assert len(tries) == 1 and lost and w.task(tid).status == "review" and "still running" in w.comments(tid)[-1]


def test_an_old_now_does_not_count_for_a_new_run(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    tid = w.card("film", folder=None)
    add(w, tid, "now")
    w.tick()
    first = w.run_of(tid)["id"]
    w.db(lambda c: drag(c, tid, "todo"))
    w.tick()
    busy_coding(w)
    w.db(lambda c: drag(c, tid, "ready"))
    w.tick(), w.tick()
    assert w.run_of(tid)["id"] == first and w.task(tid).status == "ready"


def test_pictures_approved_on_the_page_are_not_asked_about_again(tmp_path, monkeypatch):
    w = media_world(tmp_path, monkeypatch)
    w.store.put("templates", {**w.store.get("templates", "pics"), "id": "sign", "approve": True})
    tid = w.card("sign", folder=None)
    w.until(tid, "review")
    w.mod.approve_run(w.store, w.run_of(tid)["id"], "approve")
    w.tick()
    assert w.task(tid).status == "done"


def test_allow_and_deny_together_is_deny(tmp_path, monkeypatch):
    w, tid, hermes = asking_card(tmp_path, monkeypatch)
    w.tick()
    add(w, tid, "allow"), add(w, tid, "no")
    w.tick()
    assert hermes.answers == [("p1", "deny")]


def test_a_refused_answer_is_not_asked_for_again(tmp_path, monkeypatch):
    w, tid, hermes = asking_card(tmp_path, monkeypatch)

    def refuse(*_a):
        raise RuntimeError("409 not pending")
    monkeypatch.setattr(w.mod.API, "answer_permission", refuse, raising=False)
    w.tick()
    add(w, tid, "allow")
    for _ in range(3):
        w.tick()
    said = w.comments(tid)
    assert len([c for c in said if "asks permission" in c]) == 1 and len([c for c in said if "could not be passed" in c]) == 1


def test_a_question_is_left_for_a_button_sender_that_is_there(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, [("Review", lambda m: CHANGES)])
    w.store.setting("card_buttons_seen", time.time())
    tid = w.card()
    w.until(tid, "review")
    box = w.store.setting("card_messages")
    assert not w.sent and [m["ask"]["kind"] for m in box["wait"]] == ["stuck"]
    m = box["wait"][0]
    assert m["ask"]["comment"] == w.run_of(tid)["card"]["asked_id"] and m["ask"]["run"] == w.run_of(tid)["id"]
    w.cards.tell(m["key"] + ":file", "MEDIA:x.png")
    w.cards.tell("other", "hello")
    w.cards.deliver()
    assert w.sent == ["hello"]                            # its files wait for it; other messages don't
    w.store.update_setting("card_messages", lambda b: {**b, "wait": [{**x, "born": 0} for x in b["wait"]]})
    w.cards.deliver()
    assert len(w.sent) == 3 and "reopen-review " + tid in w.sent[1] and w.sent[2] == "MEDIA:x.png"      # not taken in time


def test_a_question_taken_for_buttons_at_the_last_moment_is_not_sent_twice(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.cards.tell("q", "plain", ask={"kind": "stuck"})
    look = w.cards.left_for_buttons

    def late(m):
        out = look(m)
        w.cards.left_for_buttons = look                       # taken right after deliver() looked
        w.store.update_setting("card_messages", lambda b: {**b, "wait": [{**x, "taken": time.time()} for x in b["wait"]]})
        return out
    w.cards.left_for_buttons = late
    w.cards.deliver()
    assert not w.sent


def test_a_question_goes_out_at_once_when_the_button_sender_is_gone(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch, [("Review", lambda m: CHANGES)])
    w.store.setting("card_buttons_seen", time.time() - 600)
    tid = w.card()
    w.until(tid, "review")
    assert len(w.sent) == 1 and "reopen-review " + tid in w.sent[0]
