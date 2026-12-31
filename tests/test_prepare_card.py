"""Prepare card (the form's draft), and coding and video never waiting for each other. No models are called."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kanban_cards import World, kb  # noqa: E402
from test_workflows_v2 import FakeAPI, _mex, load, make  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import card_draft as cd  # noqa: E402

QWEN, NANO, CLOUD = "mac-qwen/qwen3.8-flash-next", "mac-qwen/Mistral-5-Nano", "openai-codex/b"
DRAFT = {"title": "Dark mode sticks", "task": "The choice is lost on restart. Save it.",
         "done_when": ["The choice survives a restart", "All tests pass"], "leave_alone": ["The video player"],
         "questions": [], "too_big": ""}


# ------------------------------------------------------------ reading a draft

def test_a_draft_is_read_from_the_end_of_a_reply():
    first = {**DRAFT, "title": "Old"}
    text = f"I looked at {{the}} project.\n{json.dumps(first)}\nBetter:\n```json\n{json.dumps(DRAFT, indent=1)}\n```\n"
    assert cd.parse(text) == DRAFT


def test_lists_are_made_one_line_each_without_bullets():
    d = cd.parse(json.dumps({**DRAFT, "done_when": ["- a\n b", "2. c", "c", "", 5], "leave_alone": "One thing",
                             "questions": ["a?", "b?", "c?", "d?"], "too_big": None}))
    assert d["done_when"] == ["a b", "c"] and d["leave_alone"] == ["One thing"]
    assert d["questions"] == ["a?", "b?", "c?"] and d["too_big"] == ""


@pytest.mark.parametrize("text", [
    "", None, "no json", "{broken", cd.SHAPE, json.dumps({**DRAFT, "done_when": []}), json.dumps({**DRAFT, "task": "x"}),
    json.dumps({**DRAFT, "title": ""}), json.dumps([1, 2]), json.dumps({"title": "a"})])
def test_anything_else_is_no_draft(text):
    assert cd.parse(text) is None


# ------------------------------------------------------------ the form's button

class Chat(FakeAPI):
    def __init__(self, *answers):
        super().__init__([])
        self.answers = list(answers)

    def answer(self, profile, sid, message, who):
        self.calls.append((sid, who, message))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def ask(w, **kw):
    return w.mod.kanban_draft_card({"idea": "dark mode forgets my choice", "board": "default", "template_id": "tiny",
                                    "folder": str(w.folder), "who": CLOUD, **kw})


def result(w, did, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        d = w.mod.kanban_get_draft(did)
        if d["status"] != "working":
            return d
        time.sleep(0.01)
    raise AssertionError("still working")


def drafting(tmp_path, monkeypatch, *answers):
    w = World(tmp_path, monkeypatch)
    w.mod.API = Chat(*answers)
    return w


def test_an_idea_becomes_a_draft_and_no_card(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch, json.dumps(DRAFT))
    w.mod.kanban_set_limits({"board": "default", "limits": "Never touch the tablet."})
    d = result(w, ask(w)["id"])
    assert d["status"] == "done" and d["draft"] == DRAFT
    (sid, who, message), = w.mod.API.calls
    assert who == CLOUD and "dark mode forgets my choice" in message and str(w.folder) in message
    assert "Never touch the tablet." in message and "Do not create, change or delete" in message
    assert w.db(kb.list_tasks) == [] and w.store.all("runs") == []


def test_the_drafting_session_never_gets_or_starts_a_workflow(tmp_path, monkeypatch):
    seen = []
    w = drafting(tmp_path, monkeypatch)
    w.mod.API.chat = lambda profile, sid, message, who, **kw: (
        seen.append((w.mod.is_step_session(w.store, profile, sid), w.mod.hook_context(w.store, profile, sid))), json.dumps(DRAFT))[1]
    w.store.setting("default_workflow", "tiny")
    result(w, ask(w)["id"])
    assert len(seen) == 1 and seen[0][0] and not seen[0][1]


def test_an_unusable_reply_is_asked_for_once_more(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch, "Here you go!", json.dumps(DRAFT))
    assert result(w, ask(w)["id"])["draft"] == DRAFT
    assert w.mod.API.calls[0][0] == w.mod.API.calls[1][0]
    w = drafting(tmp_path / "b", monkeypatch, "no", "still no")
    d = result(w, ask(w)["id"])
    assert d["status"] == "failed" and "no usable draft" in d["error"]


def test_a_model_error_and_a_restart_are_told(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch, RuntimeError("usage limit reached"))
    d = result(w, ask(w)["id"])
    assert d["status"] == "failed" and "usage limit reached" in d["error"]
    w.store.setting("card_draft:draft-old", {"status": "working", "at": time.time() - 3600})
    assert "restarted" in w.mod.kanban_get_draft("draft-old")["error"]
    with pytest.raises(w.mod.HTTPException) as e:
        w.mod.kanban_get_draft("draft-none")
    assert e.value.status_code == 404


def test_old_drafts_are_cleared_away(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch, json.dumps(DRAFT))
    w.store.setting("card_draft:draft-old", {"status": "done", "at": time.time() - 2 * 86400})
    w.store.setting("draft_session:default:s-old", {"at": time.time() - 2 * 86400})
    w.store.setting("card_draft:draft-new", {"status": "done", "at": time.time()})
    result(w, ask(w)["id"])
    keys = [k for k, _ in w.store.settings_like("card_draft:") + w.store.settings_like("draft_session:")]
    assert "card_draft:draft-new" in keys and not any("old" in k for k in keys)


@pytest.mark.parametrize("change,code", [
    ({"idea": "short"}, 422), ({"idea": "x" * 8001}, 422), ({"template_id": "none"}, 422), ({"board": "none"}, 404),
    ({"folder": "relative"}, 422), ({"chat_profile": "nobody"}, 422), ({"who": "claude-code"}, 422), ({"who": "junk"}, 422)])
def test_what_cannot_be_drafted_is_refused(tmp_path, monkeypatch, change, code):
    w = drafting(tmp_path, monkeypatch)
    with pytest.raises(w.mod.HTTPException) as e:
        ask(w, **change)
    assert e.value.status_code == code and w.mod.API.calls == []


def test_a_local_draft_waits_its_turn_but_a_cloud_draft_does_not(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch, json.dumps(DRAFT), json.dumps(DRAFT))
    run = {"id": "r1", "name": "Loop", "status": "running", "mode": "code", "task": "t", "workspace": "",
           "executions": [{**_mex("a", NANO), "status": "running"}]}
    w.store.put("runs", run)
    with pytest.raises(w.mod.HTTPException) as e:
        ask(w, who=QWEN)
    assert e.value.status_code == 409 and "another model" in e.value.detail
    assert result(w, ask(w)["id"])["status"] == "done"
    w.store.put("runs", {**run, "status": "done", "executions": [{**_mex("a", NANO), "status": "done"}]})
    assert result(w, ask(w, who=QWEN)["id"])["status"] == "done"


def test_what_to_leave_alone_goes_on_the_card(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    body = {"board": "default", "template_id": "tiny", "folder": str(w.folder), "title": DRAFT["title"], "task": DRAFT["task"],
            "finish_line": "\n".join(DRAFT["done_when"]), "leave_alone": "- The video player\n\nThe saved list"}
    text = w.task(w.mod.kanban_create_card(body)["id"]).body
    assert "OUT OF SCOPE (do not change or touch)\n- The video player\n- The saved list\n\nDONE WHEN\n" in text
    assert w.mod.finish_line.parse(text) == DRAFT["done_when"]
    with pytest.raises(w.mod.HTTPException) as e:
        w.mod.kanban_create_card({**body, "leave_alone": "x" * 301})
    assert "Leave alone" in e.value.detail


# ------------------------------------------------------------ coding and video never wait for each other

def runs_of(monkeypatch, store, *runs):
    monkeypatch.setattr(store, "all", lambda kind: list(runs) if kind == "runs" else [])


def run(rid, *steps, video=False, **kw):
    return {"id": rid, "name": "Video" if video else "Loop", "status": "running", "mode": "media" if video else "code",
            "mac_render": video, "executions": list(steps), **kw}


def running(i, who, kind="implement"):
    return {**_mex(i, who, kind), "status": "running"}


def test_coding_that_waits_for_a_video_step_does_not_hold_the_video(tmp_path, monkeypatch):
    """2026-12-26: a video's Qwen step waited for "coding goes first" while both reviews waited for that step."""
    mod = load(tmp_path, monkeypatch)
    store, runner = make(mod, tmp_path, FakeAPI([]), loaded="qwen")
    runner.video_queue = True
    video = run("v", running("make", QWEN), video=True)
    reviews = run("c", _mex("nano", NANO))
    runs_of(monkeypatch, store, video, reviews)
    assert runner.pick([(reviews, reviews["executions"][0])], [(video, video["executions"][0])]) == []
    assert runner.coding_label() is None
    t = [mod.now()]
    monkeypatch.setattr(mod, "now", lambda: t[0] + mod.MAC_SWITCH_AFTER_S * 2)       # also after a long wait
    assert runner.coding_label() is None


@pytest.mark.parametrize("video_step,coding,want", [
    (QWEN, [_mex("q", QWEN)], "Loop"),                                    # same model: it starts beside the video step
    (QWEN, [_mex("cloud", CLOUD)], "Loop"),                               # cloud: never waits for the server
    (QWEN, [_mex("n", NANO), _mex("cloud", CLOUD)], "Loop"),
    (QWEN, [running("q", QWEN), _mex("n", NANO)], "Loop"),                # a step works: the video waits for it
    (CLOUD, [_mex("n", NANO)], "Loop"),                                   # the video's own step isn't on the server
    (QWEN, [_mex("n", NANO)], None)])
def test_coding_still_goes_first_whenever_it_can_work(tmp_path, monkeypatch, video_step, coding, want):
    mod = load(tmp_path, monkeypatch)
    store, runner = make(mod, tmp_path, FakeAPI([]), loaded="qwen")
    runner.video_queue = True
    runs_of(monkeypatch, store, run("v", running("make", video_step), video=True), run("c", *coding))
    for mode in ("qwen", "video"):                                        # waiting in line, or rendering right now
        runner.loaded = lambda url, mode=mode: mode
        assert runner.coding_label() == want, mode


def test_two_coding_runs_held_by_the_switching_rule_do_not_hold_the_video(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    store, runner = make(mod, tmp_path, FakeAPI([]), loaded="qwen")
    monkeypatch.setattr(mod, "now", lambda: 10_000.0)
    long_ago = 10_000.0 - mod.MAC_SWITCH_AFTER_S
    runs_of(monkeypatch, store, run("v", running("make", QWEN), video=True), run("c", _mex("q", QWEN, queued=9_999.0)),
            run("d", _mex("n", NANO, queued=long_ago)))
    assert runner.coding_label() is None


def test_without_a_video_nothing_changes(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    store, runner = make(mod, tmp_path, FakeAPI([]), loaded="qwen")
    monkeypatch.setattr(runner, "pick", lambda *a, **k: pytest.fail("not needed"))
    runs_of(monkeypatch, store, run("c", _mex("n", NANO)))
    assert runner.coding_label() == "Loop"


def test_the_waiting_step_says_it_waits_for_the_video(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    store, runner = make(mod, tmp_path, FakeAPI([]), loaded="qwen")
    runner.video_queue = True
    video, code = run("v", running("make", QWEN), video=True), run("c", _mex("n", NANO))
    store.put("runs", code)
    runner.note_mac_waits([(code, code["executions"][0])], [(video, video["executions"][0])], [])
    assert 'waiting for a video to finish (workflow "Video")' in store.get("runs", "c")["executions"][0]["waiting_for"]


# ------------------------------------------------------------ pictures and video

CLIP = {"title": "Cat goes fishing", "task": "A ginger cat sits on a dock at sunrise.\nAdded by the draft: ginger, sunrise.",
        "done_when": ["The cat holds the rod", "The float dips once"], "questions": [], "too_big": ""}


def filming(tmp_path, monkeypatch, *answers):
    w = drafting(tmp_path, monkeypatch, *answers)
    w.store.put("templates", {"id": "clip", "name": "Clip", "version": 1, "mode": "media", "mac_render": True, "max_rounds": 1,
                              "fixer": "mac-qwen/a", "description": "A 5 s clip.", "steps": [
                                  {"id": "s-1", "kind": "implement", "who": "mac-qwen/a", "required": True, "title": "Create",
                                   "notes": "cartoon: flat drawing, 5 s at most"},
                                  {"id": "s-2", "kind": "review", "who": "openai-codex/b", "required": True, "title": "Look"}]})
    return w


def test_a_video_idea_fills_the_one_box_and_makes_a_card(tmp_path, monkeypatch):
    w = filming(tmp_path, monkeypatch, json.dumps(CLIP))
    w.mod.kanban_set_limits({"board": "default", "limits": "No logos."})
    d = result(w, ask(w, idea="a cat that goes fishing", template_id="clip", folder="")["id"])["draft"]
    assert d["done_when"] == d["leave_alone"] == []
    assert d["task"] == CLIP["task"] + "\n\nRIGHT WHEN YOU SEE\n- The cat holds the rod\n- The float dips once"
    message = w.mod.API.calls[0][2]
    for part in ("a cat that goes fishing", "A 5 s clip.", "flat drawing, 5 s at most", "No logos.", "Do not use any tools"):
        assert part in message
    assert "FOLDER WITH" not in message and "leave_alone" not in message and w.db(kb.list_tasks) == []
    body = w.task(w.mod.kanban_create_card({"board": "default", "template_id": "clip", "title": d["title"], "task": d["task"],
                                            "finish_line": "", "leave_alone": ""})["id"]).body
    assert "The float dips once" in body and w.mod.finish_line.parse(body) == []


def test_a_video_draft_names_the_reference_folder_and_retries_in_its_own_shape(tmp_path, monkeypatch):
    w = filming(tmp_path, monkeypatch, "Sure!", json.dumps(CLIP))
    assert result(w, ask(w, template_id="clip")["id"])["status"] == "done"
    assert str(w.folder) in w.mod.API.calls[0][2] and cd.MEDIA_SHAPE in w.mod.API.calls[1][2]


def test_a_local_video_draft_waits_while_the_server_works(tmp_path, monkeypatch):
    w = filming(tmp_path, monkeypatch)
    w.store.put("runs", {"id": "r1", "name": "Clip", "status": "running", "mode": "media", "mac_render": True, "task": "t",
                         "workspace": "", "executions": [{**_mex("a", CLOUD), "status": "running"}]})
    with pytest.raises(w.mod.HTTPException) as e:
        ask(w, template_id="clip", folder="", who=QWEN)
    assert e.value.status_code == 409


# ------------------------------------------------------------ a local draft and the runs share one server

def test_no_local_step_starts_while_a_local_draft_is_written(tmp_path, monkeypatch):
    go = threading.Event()
    w = drafting(tmp_path, monkeypatch)
    w.mod.API.chat = lambda *a, **k: go.wait(8) and json.dumps(DRAFT)
    did = ask(w, who=QWEN)["id"]
    with pytest.raises(w.mod.HTTPException) as e:
        ask(w, who=QWEN)
    assert e.value.status_code == 409 and "another draft" in e.value.detail
    steps = [{**_mex("local", NANO), "status": "ready"}, {**_mex("cloud", CLOUD), "status": "ready"}]
    w.store.put("runs", {"id": "r1", "name": "Loop", "status": "running", "mode": "code", "task": "t", "workspace": "",
                         "profile": "default", "executions": steps})
    monkeypatch.setattr(w.runner, "execute", lambda *a: None)
    assert w.runner.launch("r1", "cloud") and not w.runner.launch("r1", "local")
    assert "card draft" in w.store.get("runs", "r1")["executions"][0]["waiting_for"]
    go.set()
    assert result(w, did)["status"] == "done"
    assert w.runner.launch("r1", "local")


def test_a_refused_or_failed_local_draft_frees_the_server(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch)
    w.mod.API.answers = [w.mod.HermesAPIError(500, "no")]
    result(w, ask(w, who=QWEN)["id"])                                         # refused by Hermes: no turn
    assert w.store.setting(w.mod.LOCAL_DRAFT) is None
    w.store.put("runs", {"id": "r1", "name": "L", "status": "running", "mode": "code", "task": "t", "workspace": "",
                         "executions": [{**_mex("a", NANO), "status": "running"}]})
    with pytest.raises(w.mod.HTTPException):
        ask(w, who=QWEN)
    assert w.store.setting(w.mod.LOCAL_DRAFT) is None


def test_a_draft_that_breaks_off_keeps_the_server_until_hermes_says_its_turn_ended(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch)
    over = []

    def chat(profile, sid, message, who, on_run=None, **kw):
        on_run("gw1")
        raise w.mod.StepTimeLimit("late")
    w.mod.API.chat = chat
    w.runner.api = w.mod.API
    w.mod.API.run_ended = lambda profile, run_id: run_id in over
    assert result(w, ask(w, who=QWEN)["id"])["status"] == "failed"
    held = lambda: w.store.setting(w.mod.LOCAL_DRAFT)
    assert held()["runs"] == ["gw1"] and held()["left"]
    w.store.setting(w.mod.LOCAL_DRAFT, {**held(), "until": 0})                 # time alone frees nothing
    w.runner.settle_draft()
    assert held()
    with pytest.raises(w.mod.HTTPException):
        ask(w, who=QWEN)
    over.append("gw1")
    w.runner.settle_draft()
    assert held() is None


def test_a_draft_that_cannot_start_leaves_nothing_reserved(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch)
    monkeypatch.setattr(threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("no threads")))
    with pytest.raises(RuntimeError):
        ask(w, who=QWEN)
    assert w.store.setting(w.mod.LOCAL_DRAFT) is None


def test_a_connection_lost_before_the_run_id_keeps_the_server_until_the_session_is_quiet(tmp_path, monkeypatch):
    w = drafting(tmp_path, monkeypatch, RuntimeError("The step's stream ended before Hermes reported how the turn ended."))
    w.runner.api = w.mod.API
    state = {"busy": True, "last_activity_at": 0, "final": None}
    monkeypatch.setattr(w.mod, "session_state", lambda profile, sid: state)
    assert result(w, ask(w, who=QWEN)["id"])["status"] == "failed"
    held = lambda **k: w.store.setting(w.mod.LOCAL_DRAFT, *([{**w.store.setting(w.mod.LOCAL_DRAFT), **k}] if k else []))
    assert held()["session"] and held()["left"]
    held(until=0, sent_at=0)
    w.runner.settle_draft()
    assert held() and w.mod.draft_holds(held())                                # busy: kept, however late it is
    monkeypatch.setattr(w.mod, "session_state", lambda profile, sid: None)
    held(until=time.time() - 60)
    w.runner.settle_draft()
    assert held()                                                             # unreadable: kept for an hour more
    monkeypatch.setattr(w.mod, "session_state", lambda profile, sid: state)
    state["busy"] = False
    held(sent_at=time.time())
    w.runner.settle_draft()
    assert held()                                                             # only just sent: Hermes may not show it yet
    held(sent_at=0)
    w.runner.settle_draft()
    assert held() is None
