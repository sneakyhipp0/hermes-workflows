"""The finish line and the board limits, against Hermes' real Kanban code in a temporary home. No models are called."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kanban_cards import World, kb  # noqa: E402
import test_workflows_v2  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import finish_line as fl  # noqa: E402

ITEMS = ["Says hello", "All tests pass"]
BODY = "Add a greeting to hello.py and test it.\n\nDONE WHEN\n- Says hello\n- All tests pass"


def review(one, two, verdict):
    return f"Looked at it.\n\nFINISH LINE RESULTS\n1. {one}\n2. {two}\n\nVERDICT: {verdict}"


GOOD = review("PASS - hello.py:1", "PASS - 4 passed", "PASS")
BAD = review("PASS - hello.py:1", "FAIL - test_x breaks", "CHANGES_REQUIRED")


def world(tmp_path, monkeypatch, *answers, rounds=5):
    """The reviewer gives *answers* in turn; the last one stays."""
    left = list(answers)
    w = World(tmp_path, monkeypatch, [("Review", lambda m: left.pop(0) if len(left) > 1 else left[0])])
    t = w.store.get("templates", "tiny")
    w.store.put("templates", {**t, "max_rounds": rounds})
    return w


# ------------------------------------------------------------ reading the card

@pytest.mark.parametrize("text,items", [
    ("Do it.\n\nDONE WHEN\n- a b\n- c d", ["a b", "c d"]),
    ("## Done when:\n1. a\n2) b\n\n   more of b\n\nMUST NOT CHANGE\n- c", ["a", "b more of b"]),
    ("**Acceptance criteria**\n- [ ] a\n- [x] b", ["a", "b"]),
    ("Finish line\n* a\n* a", ["a"]),
    ("DONE WHEN\nAll of the above holds and the suite passes.\n- not an item", []),
    ("It is done when it works.\n- not an item", []),
    ("- just a list", []), ("", []), (None, [])])
def test_the_list_is_read_from_the_card(text, items):
    assert fl.parse(text) == items


def test_what_the_form_writes_is_read_back():
    assert fl.parse("Task.\n\n" + fl.section(ITEMS) + "\n\nWorkflow profile: default") == ITEMS


# ------------------------------------------------------------ reading a review

@pytest.mark.parametrize("line,state", [
    ("1. PASS - ok", "pass"), ("**1.** **PASS** - ok", "pass"), ("| 1 | FAIL | broken |", "fail"), ("- 1. ✅ PASS: ok", "pass"),
    ("Item 1: PASSED - ok", "pass"), ("1. NOT CHECKED - other step", "open"), ("1. Says hello - FAIL - no", "fail"),
    ("1. PASS - a changed test turns to FAIL", "pass"), ("1. The tests PASS - FAIL - two broke", None),
    ("1. looks fine, tests pass", None), ("1 thing: I saw no FAIL", None), ("10. FAIL - x", None), ("", None)])
def test_a_result_line(line, state):
    got = fl.results(f"text\n## {fl.RESULTS}\n{line}\nVERDICT: PASS", 2)
    assert got.get(1, (None,))[0] == state


def test_only_the_last_block_counts_and_a_contradiction_never_passes():
    assert fl.results(f"{fl.RESULTS}\n1. FAIL - x\n\n{fl.RESULTS}\n1. PASS - y\nVERDICT: PASS\n1. FAIL - z", 1) == {1: ("pass", "y")}
    assert fl.results(f"{fl.RESULTS}\n1. PASS - x\n1. FAIL - y", 1)[1][0] == "fail"
    assert fl.results("1. PASS - no heading", 1) == {}
    assert fl.results(f"{fl.RESULTS}\n1. PASS - ok\n   3 tests that FAIL elsewhere\n2. PASS - ok", 3).keys() == {1, 2}


def block(*states):
    return fl.RESULTS + "\n" + "\n".join(f"{n}. {s} - why{n}" for n, s in enumerate(states, 1))


@pytest.mark.parametrize("a,b,b_required,state", [
    ("PASS", "PASS", True, "pass"), ("PASS", "NOT CHECKED", True, "pass"), ("NOT CHECKED", "PASS", True, "pass"),
    ("PASS", "FAIL", True, "fail"), ("FAIL", "PASS", True, "fail"), ("NOT CHECKED", "NOT CHECKED", True, "open"),
    ("PASS", "FAIL", False, "open")])
def test_two_reviewers_together(a, b, b_required, state):
    assert fl.score(["x"], [("A", True, block(a)), ("B", b_required, block(b))])[0]["state"] == state


def test_nothing_reported_is_open():
    assert [r["state"] for r in fl.score(ITEMS, [("A", True, "Fine.\nVERDICT: PASS")])] == ["open", "open"]


# ------------------------------------------------------------ a card's rounds

def test_all_items_done_finishes_the_card_by_itself(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, GOOD)
    tid = w.card(body=BODY)
    w.until(tid, "done")
    assert w.run_of(tid)["finish_line"] == ITEMS and w.run_of(tid)["round"] == 0
    assert any("Finish line: 2 of 2 done" in c for c in w.comments(tid))
    assert "Finish line: 2 of 2 done" in w.db(lambda c: kb.list_runs(c, tid))[-1].summary
    ask = {w.api.sessions[s][1].split(" · ")[-1]: m for s, _who, m in w.api.calls}
    review_prompt = next(m for _s, _w, m in w.api.calls if "INDEPENDENT REVIEWER" in m)
    maker_prompt = next(m for _s, _w, m in w.api.calls if "Make the change directly" in m)
    assert "2. All tests pass" in review_prompt and fl.RESULTS in review_prompt and ask
    assert "2. All tests pass" in maker_prompt and fl.RESULTS not in maker_prompt


def test_a_failed_item_starts_a_fix_round_and_shows_on_the_card(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, BAD, GOOD)
    tid = w.card(body=BODY)
    w.until(tid, "done")
    assert w.run_of(tid)["round"] == 1
    first = next(c for c in w.comments(tid) if c.startswith("First pass") and "Review" in c)
    assert "1 of 2 done" in first and "2. All tests pass - test_x breaks" in first and "Says hello" not in first
    assert "leave them alone" in next(m for _s, _w, m in w.api.calls if "Fix the code problems" in m)


def test_an_item_that_fails_twice_asks_early_and_a_reply_gives_it_a_fresh_count(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, BAD)
    tid = w.card(body=BODY)
    w.until(tid, "review")
    run = w.run_of(tid)
    assert run["round"] == 1 and run["stuck"] == [2] and run["max_rounds"] == 5
    q = w.comments(tid)[-1]
    assert "item 2 (All tests pass) failed 2 times" in q and "1 of 2 done" in q and "used up" not in q
    assert "failed 2 times" in w.sent[0]
    w.reply(tid, "continue")
    w.tick()
    w.until(tid, "review")
    assert w.run_of(tid)["round"] == 3                    # the reply's round and one more, not just one
    assert w.run_of(tid)["owner_rounds"] == 1


def test_resume_on_the_workflows_page_goes_on_after_an_early_question(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, BAD, BAD, GOOD)
    tid = w.card(body=BODY)
    w.until(tid, "review")
    monkeypatch.setattr(w.mod, "services", lambda: (w.store, w.runner))
    w.mod.resume_run(w.run_of(tid)["id"])
    w.tick()
    w.until(tid, "done")
    assert w.run_of(tid)["round"] == 2 and not w.run_of(tid)["stuck"]


def test_different_items_failing_do_not_ask_early(tmp_path, monkeypatch):
    other = review("FAIL - says bye", "PASS - 4 passed", "CHANGES_REQUIRED")
    w = world(tmp_path, monkeypatch, BAD, other, GOOD)
    tid = w.card(body=BODY)
    w.until(tid, "done")
    assert w.run_of(tid)["round"] == 2


def test_pass_beside_a_failed_item_is_not_a_pass(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, review("PASS - ok", "FAIL - broken", "PASS"), GOOD)
    tid = w.card(body=BODY)
    w.until(tid, "done")
    run = w.run_of(tid)
    assert run["round"] == 1 and [e["verdict"] for e in run["executions"] if e["kind"] == "review"] == ["CHANGES_REQUIRED", "PASS"]


def test_a_real_bug_outside_the_list_still_starts_a_round(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, review("PASS - ok", "PASS - ok", "CHANGES_REQUIRED"), GOOD)
    tid = w.card(body=BODY)
    w.until(tid, "done")
    assert w.run_of(tid)["round"] == 1


@pytest.mark.parametrize("answer,left", [(review("PASS - ok", "NOT CHECKED - no time", "PASS"), 1), ("Fine.\nVERDICT: PASS", 2)])
def test_unconfirmed_items_wait_for_the_owner_without_using_rounds(tmp_path, monkeypatch, answer, left):
    w = world(tmp_path, monkeypatch, answer)
    tid = w.card(body=BODY)
    w.until(tid, "review")
    assert w.run_of(tid)["status"] == "done" and w.run_of(tid)["round"] == 0
    assert f"{left} of 2 finish-line items were not confirmed" in w.comments(tid)[-1]
    w.reply(tid, "approve")
    w.tick()
    assert w.task(tid).status == "done"


def test_a_workflow_without_a_reviewer_waits_for_the_owner(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, GOOD)
    t = w.store.get("templates", "tiny")
    w.store.put("templates", {**t, "steps": t["steps"][:1]})
    tid = w.card(body=BODY)
    w.until(tid, "review")
    assert "2 of 2 finish-line items were not confirmed" in w.comments(tid)[-1]


def test_approving_on_the_page_accepts_unconfirmed_items(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, "Fine.\nVERDICT: PASS")
    tid = w.card("signoff", body=BODY)
    w.until(tid, "review")
    w.mod.approve_run(w.store, w.run_of(tid)["id"], "approve")
    w.tick()
    assert w.task(tid).status == "done"


def test_claude_codes_own_block_counts_not_its_hosts(tmp_path, monkeypatch):
    host = f"CLAUDE CODE OUTPUT BEGIN\n{BAD}\nCLAUDE CODE OUTPUT END\n{review('PASS - x', 'PASS - x', 'PASS')}"
    w = world(tmp_path, monkeypatch, host, f"CLAUDE CODE OUTPUT BEGIN\n{GOOD}\nCLAUDE CODE OUTPUT END\nVERDICT: PASS")
    t = w.store.get("templates", "tiny")
    t["steps"][1]["who"] = w.mod.CLAUDE_CODE
    w.store.put("templates", t)
    w.store.setting("board_limits:default", "Never push.")
    tid = w.card(body=BODY)
    w.until(tid, "done")
    assert w.run_of(tid)["round"] == 1
    m = next(m for _s, _w, m in w.api.calls if "WHO DOES THIS STEP" in m)
    assert "Put this whole FINISH LINE section in the brief" in m and "Put the BOARD LIMITS above in that brief" in m


def test_a_list_in_a_later_comment_wins(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, "Fine.\n" + block("PASS") + "\nVERDICT: PASS")
    tid = w.card(body=BODY)
    w.db(lambda c: kb.add_comment(c, tid, "owner", "Done when\n- Only this"))
    w.until(tid, "done")
    assert w.run_of(tid)["finish_line"] == ["Only this"]


def test_a_card_without_a_list_and_a_chat_run_are_told_nothing_new(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, "Good.\nVERDICT: PASS")
    tid = w.card()
    w.until(tid, "done")
    chat = w.mod.new_run(w.store.get("templates", "tiny"), BODY, "", "default", "")
    w.store.put("runs", chat)
    w.store.setting("board_limits:default", "Never push.")
    for _ in range(50):
        w.runner.step_once()
        for t in list(w.runner.active.values()):
            t.join(5)
    assert w.store.get("runs", chat["id"])["status"] == "done"
    assert not any("FINISH LINE" in m or "BOARD LIMITS" in m for _s, _w, m in w.api.calls)
    assert not any("inish line" in c for c in w.comments(tid))


# ------------------------------------------------------------ the form and the board's limits

def form(w, **kw):
    return w.mod.kanban_create_card({"board": "default", "template_id": "tiny", "title": "T", "task": "A long enough task.",
                                     "folder": str(w.folder), **kw})


def test_the_forms_lines_reach_the_card_and_the_run(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, GOOD)
    tid = form(w, finish_line="- Says hello\n\n 2. All tests pass\nSays hello\n")["id"]
    assert "DONE WHEN\n- Says hello\n- All tests pass" in w.task(tid).body
    w.until(tid, "done")
    assert w.run_of(tid)["finish_line"] == ITEMS


@pytest.mark.parametrize("lines,says", [("\n".join(f"item {i}" for i in range(21)), "at most 20"), ("x" * 301, "under 300")])
def test_the_form_refuses_too_much(tmp_path, monkeypatch, lines, says):
    w = world(tmp_path, monkeypatch, GOOD)
    with pytest.raises(w.mod.HTTPException) as e:
        form(w, finish_line=lines)
    assert says in e.value.detail and not w.mod.kanban_open_cards("default")


def test_limits_reach_every_step_and_are_read_again_when_work_goes_on(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, BAD, BAD, GOOD)
    w.mod.kanban_set_limits({"board": "default", "limits": " Never touch the tablet.\r\nNo pushes. "})
    assert w.mod.kanban_overview()["boards"][0]["limits"] == "Never touch the tablet.\nNo pushes."
    tid = w.card(body=BODY)
    w.until(tid, "review")
    assert w.api.calls and all("BOARD LIMITS" in m and "Never touch the tablet.\nNo pushes." in m
                               and m.index("BOARD LIMITS") < m.index("TASK FROM THE OWNER") for _s, _w, m in w.api.calls)
    before = len(w.api.calls)
    w.mod.kanban_set_limits({"board": "default", "limits": "Never use the F: drive."})
    w.reply(tid, "continue")
    w.tick()
    w.until(tid, "done")
    later = w.api.calls[before:]
    assert later and all("F: drive" in m and "tablet" not in m for _s, _w, m in later)


def test_limits_belong_to_one_board_and_have_a_size(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, GOOD)
    from hermes_cli import kanban_db_boards
    kanban_db_boards.create_board("other", name="Other")
    w.mod.kanban_set_limits({"board": "other", "limits": "Never push."})
    tid = w.card()
    w.until(tid, "done")
    assert not any("BOARD LIMITS" in m for _s, _w, m in w.api.calls)
    for body, code in (({"board": "other", "limits": "x" * 2001}, 422), ({"board": "nope", "limits": "x"}, 404)):
        with pytest.raises(w.mod.HTTPException) as e:
            w.mod.kanban_set_limits(body)
        assert e.value.status_code == code
    assert {b["slug"]: b["limits"] for b in w.mod.kanban_overview()["boards"]}["other"] == "Never push."


def test_a_picture_card_gets_the_limits_but_no_scoring(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, GOOD)
    t = w.store.get("templates", "tiny")
    w.store.put("templates", {**t, "id": "pics", "name": "Pics", "mode": "media"})
    w.store.setting("board_limits:default", "Never push.")
    tid = w.card("pics", folder=None, body=BODY)
    w.until(tid, "review")
    assert w.run_of(tid)["finish_line"] == [] and all("Never push." in m for _s, _w, m in w.api.calls)
    assert not any(fl.RESULTS in m for _s, _w, m in w.api.calls)


@pytest.mark.parametrize("line", ["1. PASS / FAIL - could not tell", "1. PASS or FAIL", "1. PASS/NOT CHECKED", "| 1 | PASS | FAIL |",
                                  "1. **PASS** / **FAIL** - ?"])
def test_two_results_at_once_never_count_as_done(line):
    mod = sys.modules["finish_line"]
    assert mod.score(["x"], [("A", True, f"{mod.RESULTS}\n{line}\nVERDICT: PASS")])[0]["state"] == "open"


def test_words_after_a_pass_do_not_undo_it():
    mod = sys.modules["finish_line"]
    for line in ("1. PASS - FAIL cases are covered too", "1. PASS - pass/fail shown in a.py:3", "1. PASS, passed twice"):
        assert mod.score(["x"], [("A", True, f"{mod.RESULTS}\n{line}\nVERDICT: PASS")])[0]["state"] == "pass", line
