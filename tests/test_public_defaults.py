"""What a fresh install gets: generic presets, no local server, no fallback rule, settings read from config.yaml."""
import importlib.util
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "dashboard" / "plugin_api.py"


def load(tmp_path, monkeypatch, config: str = ""):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("WORKFLOWS_NO_AUTOSTART", "1")
    monkeypatch.delenv("WORKFLOWS_MEDIA_ROOT", raising=False)
    if config:
        (tmp_path / "config.yaml").write_text(config, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("wf_public_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["wf_public_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_fresh_store_gets_generic_presets_that_use_the_profile_default(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    store = mod.Store(tmp_path / "wf.sqlite")
    mod.seed_presets(store)
    names = sorted(t["name"] for t in store.all("templates"))
    assert names == ["Build & Review", "Build & Two Reviews", "Fast Build", "Quick Fix"]
    for t in store.all("templates"):
        assert {s["who"] for s in t["steps"]} - {"script"} == {mod.DEFAULT_MODEL} and t["fixer"] == mod.DEFAULT_MODEL
        assert t.get("mode", "code") == "code"
    text = repr(store.all("templates")).lower()
    for word in ("qwen", "deepseek", "codex", "mac", "astra"):
        assert word not in text


def test_without_settings_nothing_is_local_and_claude_code_runs_on_the_profile_default(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch)
    assert mod.mac_mode("mac-qwen/qwen3.8-flash-next") is None          # no local server configured
    assert mod.mac_gate_url() is None
    assert mod.split_who("claude-code") == ("", "")                      # the profile's default model
    assert mod.step_effort("qwen3.8-flash-next") == ""
    assert mod.media_root() == Path.home() / "Videos" / "Hermes Workflows"
    rules = mod.mac_rules()
    assert "RENDERING RULES" in rules and "this profile's own image/video skills" in rules


def test_the_fallback_rule_is_off_unless_turned_on(tmp_path, monkeypatch):
    cfg = "model:\n  default: main-model\n  provider: openrouter\nfallback_providers:\n  - provider: openrouter\n    model: x\n"
    mod = load(tmp_path, monkeypatch, cfg)
    sent, answered = [], ["main-model"]
    monkeypatch.setattr(mod.HermesAPI, "_chat_stream", lambda self, p, s, b, d=None, on_run=None:
                        sent.append(b) or {"status": "completed", "message": {"content": "ok"}})
    monkeypatch.setattr(mod, "session_routes", lambda p, sid: [{"model": m, "provider": "openrouter", "base_url": ""}
                                                                for m in answered])
    api = mod.HermesAPI()
    assert api.chat("default", "s1", "hi", mod.DEFAULT_MODEL) == "ok"     # runs: the rule is off
    answered[:] = ["main-model", "x"]                                     # the fallback answered a turn
    with pytest.raises(RuntimeError, match="fallback"):
        api.chat("default", "s1", "hi", mod.DEFAULT_MODEL)
    answered[:] = ["main-model"]
    (tmp_path / "config.yaml").write_text(cfg + "plugins:\n  entries:\n    workflows:\n      settings:\n"
                                          "        block_fallback: true\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="fallback"):
        api.chat("default", "s1", "hi", mod.DEFAULT_MODEL)
    assert len(sent) == 2


def test_settings_come_from_config_yaml_profile_first_and_wrong_types_are_ignored(tmp_path, monkeypatch):
    root = ("plugins:\n  entries:\n    workflows:\n      settings:\n"
            "        local_providers: [lab]\n        local_parallel: 3\n        local_one_at_a_time: [big]\n"
            "        local_model_groups: {70b: big}\n        claude_code_host: lab/small-1\n"
            "        step_effort: {small-1: medium, odd: banana}\n        media_folder: 'D:/renders'\n"
            "        local_status_url: http://lab:9/status\n        block_fallback: 'yes'\n")
    mod = load(tmp_path, monkeypatch, root)
    assert mod.mac_mode("lab/small-1") == "small-1" and mod.mac_mode("custom:lab/llama-70b") == "big"
    assert mod.mac_mode("openai-codex/x") is None
    assert mod.local_cap("big") == 1 and mod.local_cap("small-1") == 3
    assert mod.split_who("claude-code") == ("lab", "small-1")
    assert mod.step_effort("small-1") == "medium" and mod.step_effort("odd") == ""    # unknown effort ignored
    assert mod.mac_gate_url() == "http://lab:9/status"
    assert mod.media_root() == Path("D:/renders")
    assert mod.wf_setting("block_fallback", False) is False                          # a string is not a bool
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)
    (named / "config.yaml").write_text("plugins:\n  entries:\n    workflows:\n      settings:\n"
                                       "        local_parallel: 2\n", encoding="utf-8")
    assert mod.wf_setting("local_parallel", 4, "work") == 2
    assert mod.wf_setting("local_one_at_a_time", [], "work") == ["big"]              # falls back to the root home


def test_media_rules_name_the_configured_skills_with_their_folders(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch, "plugins:\n  entries:\n    workflows:\n      settings:\n"
                                      "        media_skills: [my-image, missing]\n"
                                      "        media_rules: Render on the studio box only.\n")
    skill = tmp_path / "skills" / "creative" / "my-image"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# s\n", encoding="utf-8")
    rules = mod.mac_rules()
    assert f"`my-image`: {skill}" in rules and "`missing`" in rules and "Render on the studio box only." in rules


def test_a_steps_own_profile_decides_its_claude_code_host_and_scheduling(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch, "plugins:\n  entries:\n    workflows:\n      settings:\n"
                                      "        local_providers: [lab]\n")
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)
    (named / "config.yaml").write_text("plugins:\n  entries:\n    workflows:\n      settings:\n"
                                       "        claude_code_host: lab/small-1\n        media_folder: 'E:/work'\n"
                                       "        local_providers: [ignored-here]\n", encoding="utf-8")
    assert mod.mac_mode("claude-code", "work") == "small-1"      # its host runs on the local server
    assert mod.mac_mode("claude-code") is None                   # the root profile has no host: profile default
    assert mod.mac_mode("ignored-here/m", "work") is None         # local-server settings are machine-wide (root)
    assert mod.media_root("work") == Path("E:/work")
    run = {"profile": "work", "steps": []}
    assert mod.step_profile(run) == "work" and mod.step_profile({}) == "default"


def test_a_named_profile_without_its_own_model_does_not_borrow_the_roots(tmp_path, monkeypatch):
    mod = load(tmp_path, monkeypatch, "model:\n  default: root-model\n")
    named = tmp_path / "profiles" / "work"
    named.mkdir(parents=True)
    (named / "config.yaml").write_text("agent:\n  reasoning_effort: low\n", encoding="utf-8")
    assert mod.profile_default_model("default") == "root-model" and mod.profile_default_model("work") == ""
    monkeypatch.setattr(mod, "session_routes", lambda p, sid: [{"model": "b", "provider": "x", "base_url": ""}] * 2)
    mod.verify_default("work", "s1")                                     # one single model: accepted
