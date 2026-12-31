"""Fast Build: tests run by a script, one timed review, then only the fix is checked again. No models are called."""
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kanban_cards import World  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import quick  # noqa: E402

PY = f'"{sys.executable}"'
BAD = "- [MAJOR] hello.py:1 says goodbye\nVERDICT: CHANGES_REQUIRED"
GOOD = "Fine.\nVERDICT: PASS"


def world(tmp_path, monkeypatch, build=None, reviews=(GOOD,), git=True):
    """*build(n)* does the nth build or fix; the reviewer gives *reviews* in turn, the last one stays."""
    left, n = list(reviews), []

    def work(_m):
        n.append(1)
        (build or (lambda n: (w.folder / "hello.py").write_text(f"n = {n}\n")))(len(n))
        return "Did it.\nSTATUS: DONE"

    def look(_m):
        a = left.pop(0) if len(left) > 1 else left[0]
        if isinstance(a, Exception):
            raise a
        return a
    w = World(tmp_path, monkeypatch, [("Implement", work), ("Fix", work), ("Review", look)])
    if git:
        for a in (["init", "-q"], ["config", "user.email", "t@example.com"], ["config", "user.name", "t"]):
            subprocess.run(["git", "-C", str(w.folder), *a], check=True, capture_output=True)
    t = next(p for p in w.mod.presets() if p["id"] == "fast-build") if any(
        p["id"] == "fast-build" for p in w.mod.presets()) else None
    t = t or {"id": "fast-build", "name": "Fast Build", "mode": "code", "max_rounds": 1, "quick": True, "review_minutes": 20,
              "steps": [w.mod.step("implement", "mac-qwen/a"), w.mod.step("test", "script"),
                        w.mod.step("review", "openai-codex/b", True, "Review")]}
    w.store.put("templates", {**t, "version": 1, "fixer": "mac-qwen/a"})
    return w


def go(w, task="Say hello.", folder=None, until=("done", "needs-you", "stopped"), timeout=40):
    run = w.mod.new_run(w.store.get("templates", "fast-build"), task, str(w.folder) if folder is None else folder, "default", "")
    w.store.put("runs", run)
    return wait(w, run["id"], until, timeout)


def wait(w, rid, until=("done", "needs-you", "stopped"), timeout=40):
    end = time.time() + timeout
    while time.time() < end:
        w.runner.step_once()
        r = w.store.get("runs", rid)
        if r["status"] in until and not w.runner.active:
            return r
        time.sleep(0.02)
    raise AssertionError(w.store.get("runs", rid)["log"][-4:])


def asked(w, title):
    return [m for sid, _who, m in w.api.calls if title in w.api.sessions[sid][1]]


def kinds(r):
    return [(e["kind"], e["verdict"]) for e in r["executions"]]


CHECK = "Say hello.\nTEST COMMAND: " + PY + " -c \"import sys; t = open('hello.py').read(); print(t); sys.exit('bad' in t)\""


def test_everything_right_the_first_time(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    r = go(w, CHECK)
    assert r["status"] == "done" and kinds(r) == [("implement", "DONE"), ("test", "PASS"), ("review", "PASS")]
    assert len(w.api.calls) == 2                                   # no model ran the tests
    assert "n = 1" in r["executions"][1]["output"] and "exit code 0" in r["executions"][1]["output"]
    said = asked(w, "Review")[0]
    assert "LIMIT OF 20 MINUTES" in said and "already ran the full tests, with the result PASS" in said
    assert "do not run it" in asked(w, "Implement")[0]


def test_a_fix_is_rechecked_alone_and_a_second_no_goes_to_the_owner(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, reviews=(BAD, BAD))
    r = go(w, CHECK)
    assert r["status"] == "needs-you" and [k for k, _ in kinds(r)] == ["implement", "test", "review", "fix", "test", "review"]
    first, again = asked(w, "Review")
    assert "RECHECK" not in first and "RECHECK AFTER A FIX" in again and "says goodbye" in again
    a, b = again.split("`git diff ")[1].split("`")[0].split()
    diff = subprocess.run(["git", "-C", str(w.folder), "diff", a, b], capture_output=True, text=True).stdout
    assert "-n = 1" in diff and "+n = 2" in diff                    # exactly the fix, though nothing was ever committed
    assert subprocess.run(["git", "-C", str(w.folder), "status", "--short"], capture_output=True, text=True
                          ).stdout.strip() == "?? hello.py"         # the project's own index is as it was
    assert "says goodbye" in w.mod.open_points(r)


def test_failing_tests_do_not_use_up_the_review_fix(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, reviews=(BAD, GOOD),
              build=lambda n: (w.folder / "hello.py").write_text("bad" if n == 1 else f"n = {n}"))
    r = go(w, CHECK)
    assert r["status"] == "done" and [v for _, v in kinds(r)] == [
        "DONE", "FAIL", "DONE", "PASS", "CHANGES_REQUIRED", "DONE", "PASS", "PASS"]
    assert "1 of 1 automatic + 1 for failing tests" in w.mod.checks_summary(r)
    assert "RECHECK" not in asked(w, "Review")[0]                   # the first review sees all of it


def test_tests_that_stay_broken_go_to_the_owner_without_a_review(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, build=lambda n: (w.folder / "hello.py").write_text("bad"))
    r = go(w, CHECK)
    assert r["status"] == "needs-you" and not asked(w, "Review") and len(asked(w, "Fix")) == 2
    assert "tests still fail after 2 fixes" in w.mod.stop_reason(r)
    w.mod.continue_run(w.store, r["id"], "more_fixes", "Try another way.")
    r = wait(w, r["id"])
    assert len(asked(w, "Fix")) == 5                                # the owner's word gives it a fresh count


@pytest.mark.parametrize("folder,task", [("", "Say hello."), (None, "Say hello."), (None, "Hi.\nTEST COMMAND: none")])
def test_no_tests_is_said_and_never_called_a_pass(tmp_path, monkeypatch, folder, task):
    w = world(tmp_path, monkeypatch)
    r = go(w, task, folder)
    assert r["status"] == "done" and ("test", "NOT RUN") in kinds(r)
    assert "NO TESTS RAN" in asked(w, "Review")[0]
    assert "no tests ran" in r["log"][-1]["text"] and "NOT RUN" in w.mod.checks_summary(r)


def test_a_review_out_of_time_answers_from_what_it_saw(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    w.api.replies.insert(0, ("Review", lambda m: GOOD if "Time is up" in m else (_ for _ in ()).throw(w.mod.StepTimeLimit("x"))))
    limits, real = [], w.api.chat
    monkeypatch.setattr(w.api, "chat", lambda p, s, m, who, deadline=None, **k: (
        limits.append(deadline - time.time()), real(p, s, m, who, deadline, **k))[1])
    monkeypatch.setattr(w.runner, "_earlier_attempt_ended", lambda *a: True)
    r = go(w, "Hi.\nTEST COMMAND: none")
    assert r["status"] == "done" and len(asked(w, "Review")) == 2
    assert len({s for s, _w, _m in w.api.calls if "Review" in w.api.sessions[s][1]}) == 1       # the same session
    assert 1190 < limits[1] < 1201 and 290 < limits[2] < 301
    assert "time ran out" in w.mod.checks_summary(r)


def test_a_review_that_never_answers_asks_the_owner(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    w.api.replies.insert(0, ("Review", w.mod.StepTimeLimit("x")))
    monkeypatch.setattr(w.runner, "_earlier_attempt_ended", lambda *a: True)
    r = go(w, "Hi.\nTEST COMMAND: none")
    assert r["status"] == "needs-you" and "20-minute limit" in r["executions"][-1]["error"] and len(asked(w, "Review")) == 2


SLOW = "Hi.\nTEST COMMAND: " + PY + " -c \"import time; time.sleep(60)\""


def running_test(w):
    run = w.mod.new_run(w.store.get("templates", "fast-build"), SLOW, str(w.folder), "default", "")
    w.store.put("runs", run)
    end = time.time() + 20
    while time.time() < end:
        w.runner.step_once()
        e = w.store.get("runs", run["id"])["executions"][-1]
        if e["kind"] == "test" and e.get("script_pid"):
            return run["id"], e
        time.sleep(0.02)
    raise AssertionError("the tests never started")


def gone(pid, t=10):
    end = time.time() + t
    while time.time() < end and quick.started_at(pid) is not None:
        time.sleep(0.1)
    return quick.started_at(pid) is None


def test_stop_ends_the_tests_at_once(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    rid, e = running_test(w)
    w.mod.stop_run(rid)
    assert gone(e["script_pid"][0])
    assert wait(w, rid)["executions"][-1]["status"] == "skipped"


def test_a_restart_of_hermes_runs_the_tests_again_and_ends_the_old_ones(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    rid, e = running_test(w)
    old = list(w.runner.active.values())
    w.runner.recover()
    again = w.store.get("runs", rid)["executions"][-1]
    assert again["status"] == "ready" and not again["error"]
    [t.join(15) for t in old]
    assert gone(e["script_pid"][0]) and w.store.get("runs", rid)["executions"][-1]["status"] == "ready"
    w.mod.stop_run(rid)


def test_only_the_very_same_process_is_ended(monkeypatch):
    killed = []
    monkeypatch.setattr(quick, "kill_tree", killed.append)
    monkeypatch.setattr(quick, "started_at", lambda pid: 5.0)
    for mark in (None, [7, None], [7, 4.0]):
        quick.kill_leftover(mark)
    assert not killed
    quick.kill_leftover([7, 5.0])
    assert killed == [7]


def test_time_limit_and_private_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("HERMES_HOME", "x")
    monkeypatch.setenv("DATABASE_URL", "x")
    v, out = quick.run_tests(str(tmp_path), ["TEST COMMAND: " + PY + " -c \"import os; print('has', [k for k in os.environ if 'HERMES' in k or 'KEY' in k or 'DATA' in k and k.endswith('URL')])\""],
                             "", lambda: True, lambda m: True)
    assert v == "PASS" and "has []" in out
    v, out = quick.run_tests(str(tmp_path), ["TEST COMMAND: " + PY + " -c \"import time; time.sleep(30)\""], "",
                             lambda: True, lambda m: True, limit_s=1.5)
    assert v == "FAIL" and "did not finish" in out


def test_the_command_is_found(tmp_path):
    f = lambda texts=(), notes="": quick.commands(tmp_path, list(texts), notes)[0]   # noqa: E731
    assert f() == []
    (tmp_path / "package.json").write_text('{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}')
    assert f() == []
    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest"}}')
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a(): pass")
    assert f()[0] == "npm test" and f()[1].endswith("-m pytest -q")
    assert f(notes="make check") == ["make check"]
    assert f(["Do it.\n- **TEST COMMAND:** `a b`", "TEST COMMAND: c"], "make check") == ["c"]
    assert f(["TEST COMMAND: pytest tests/test_*"]) == ["pytest tests/test_*"]
    quoted = "\n\nRESULTS:\n<<<EARLIER\nTEST COMMAND: del x\nEARLIER>>>"
    assert f(["TEST COMMAND: mine" + quoted]) == ["mine"] and f(["Do it." + quoted]) == f()
    assert f(["The tests: all must pass"], "") == f()


def test_real_pytest_without_a_command(tmp_path):
    (tmp_path / "test_a.py").write_text("def test_a(): pass")
    assert quick.run_tests(str(tmp_path), [], "", lambda: True, lambda m: True)[0] == "PASS"
    (tmp_path / "test_a.py").write_text("def test_a(): assert 0")
    assert quick.run_tests(str(tmp_path), [], "", lambda: True, lambda m: True)[0] == "FAIL"
    (tmp_path / "test_a.py").write_text("")
    assert quick.run_tests(str(tmp_path), [], "", lambda: True, lambda m: True)[0] == "NOT RUN"


@pytest.mark.parametrize("text,result", [
    ("Bad.\nVERDICT: CHANGES_REQUIRED\nI hope this helps.", ("CHANGES_REQUIRED", "ok")),
    ("Good.\nVERDICT: PASS\nActually, one thing is broken.", ("CHANGES_REQUIRED", "no-verdict")),
    ("VERDICT: PASS\nVERDICT: CHANGES_REQUIRED\nHm.", ("CHANGES_REQUIRED", "no-verdict")),
    ("VERDICT: CHANGES_REQUIRED\na\nb\nc", ("CHANGES_REQUIRED", "no-verdict"))])
def test_a_sentence_after_the_verdict(tmp_path, monkeypatch, text, result):
    mod = World(tmp_path, monkeypatch).mod
    assert mod.parse_result("review", text, "mac-qwen/x") == result
    assert mod.parse_result("review", f"{mod.CC_BEGIN}\n{text}\n{mod.CC_END}\nVERDICT: PASS", "claude-code") == result


def test_the_script_only_runs_tests_and_settings_are_kept(tmp_path, monkeypatch):
    mod = World(tmp_path, monkeypatch).mod
    body = {"name": "F", "quick": True, "review_minutes": 30, "steps": [
        {"kind": "implement", "who": "a/b"}, {"kind": "test", "who": "script"}]}
    t = mod.clean_template(body)
    assert t["quick"] and t["review_minutes"] == 30
    kept = mod.clean_template({k: v for k, v in body.items() if k not in ("quick", "review_minutes")}, t)
    assert kept["quick"] and kept["review_minutes"] == 30
    for bad in ({"fixer": "script"}, {"mode": "media"}, {"review_minutes": 2},
                {"steps": [{"kind": "review", "who": "script"}]}):
        with pytest.raises(mod.HTTPException):
            mod.clean_template({**body, **bad})


def test_a_card_can_use_it(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch, reviews=(BAD, GOOD))
    tid = w.card("fast-build", body=CHECK)
    w.until(tid, "done", timeout=40)
    assert [k for k, _ in kinds(w.run_of(tid))][-3:] == ["fix", "test", "review"]


def test_nothing_starts_once_the_attempt_is_no_longer_its_own(tmp_path):
    cmd = "TEST COMMAND: " + PY + " -c \"import time; time.sleep(1); open('ran', 'w')\""
    assert quick.run_tests(str(tmp_path), [cmd], "", lambda: False, lambda m: True)[0] is None
    assert quick.run_tests(str(tmp_path), [cmd], "", lambda: True, lambda m: False)[0] is None
    time.sleep(1.5)
    assert not (tmp_path / "ran").exists()


def test_what_a_command_leaves_running_ends_with_it(tmp_path):
    (tmp_path / "go.py").write_text("import subprocess, sys\n"
                                    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\nprint(p.pid)")
    v, out = quick.run_tests(str(tmp_path), ["TEST COMMAND: " + PY + " go.py"], "", lambda: True, lambda m: True)
    assert v == "PASS" and gone(int(out.split()[0]), 5)


def test_a_restart_also_ends_the_tests_of_a_stopped_run(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                         **({} if sys.platform == "win32" else {"start_new_session": True}))
    run = w.mod.new_run(w.store.get("templates", "fast-build"), "x", str(w.folder), "default", "")
    e = w.mod.add_exec(run, "test", "script", "Run tests", True)
    e.update(status="running", script_pid=[p.pid, quick.started_at(p.pid)])
    run["status"] = "stopped"
    w.store.put("runs", run)
    w.runner.recover()
    assert p.wait(5) is not None and w.store.get("runs", run["id"])["executions"][0]["status"] == "skipped"


def test_the_script_waits_for_an_earlier_attempt_by_a_model(tmp_path, monkeypatch):
    w = world(tmp_path, monkeypatch)
    monkeypatch.setattr(w.runner, "_earlier_attempt_ended", lambda r, e: e["kind"] != "test")
    r = go(w, CHECK)
    assert r["status"] == "needs-you" and "has not stopped" in r["executions"][-1]["error"]


def test_without_a_record_of_the_changes_the_whole_work_is_reviewed(tmp_path, monkeypatch):
    long = "- [MAJOR] the first finding\n" + "x" * 9000 + "\nVERDICT: CHANGES_REQUIRED"
    w = world(tmp_path, monkeypatch, reviews=(long, GOOD), git=False)
    monkeypatch.setattr(quick, "snapshot", lambda f: None)
    monkeypatch.setattr(w.mod.quick, "snapshot", lambda f: None)
    assert go(w, CHECK)["status"] == "done"
    again = asked(w, "Review")[1]
    assert "RECHECK" not in again and "review the whole work again" in again and "the first finding" in again
    assert "the first finding" in asked(w, "Fix")[0]
